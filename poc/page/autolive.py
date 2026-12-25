#!/usr/bin/env python3
"""The live page on its own (#119, v0.8): whenever the host's cluster is up, the house match is on the air; when it is down, the page
says offline. Nobody starts anything by hand.

It runs on the HOST, in the foreground (a systemd unit, `emesh-live-auto.service`, or `mesh host live auto`), and every --check seconds:

- asks the cluster's API server whether it is ready (`kc get --raw /readyz`);
- when it is, and the operator has made the house once (`mesh host house init`: the namespace `house` exists), makes sure the house's
  match runs: if one of its pods (server, robots, a spectator per robot) is missing it runs `mesh host house start` (which only creates what is missing). It never makes
  the house and never opens it: broadcasting players stays the operator's choice (`house open`) and each player's (their accept);
- then runs `mesh host house sync` (#152): the parties (a player's accept or leave, a close; #148 who plays under which name) and the
  players' views move within one check, with no tick typed. It is never the admission tick: no lease, machine or player is expelled;
- keeps the streamer (`streamer.py run`) running as its child, and starts it again if it stops (with a growing pause: 5 s to 5 min),
  unless the live switch is off (`mesh host live off`, or the console's `live-off`): then it stops the streamer and keeps it stopped,
  while the house match and the demo keep running, until `live on`. Its pid is in the same file `mesh host live status` reads.
  The streamer alone already says offline on panic, and the page goes offline by itself after 15 s without a frame, so a cluster that
  goes down takes the match off the air, and one that comes back puts it back.

A streamer that the page refused (exit 4: a wrong stream token) is not started again: that needs the operator (page-server.sh
stream-token). SIGTERM stops the streamer (which tells the page offline) and then this.

    autolive.py --url https://page.example.org [--cacert FILE] [--mesh poc/mesh] [--state poc/.state] [--check 30] [--once] run

Exit codes: 0 stopped (SIGTERM, or --once done); 2 bad arguments or no stream token; 4 the page refused the stream token. The unit
does not restart it on 2 or 4 (RestartPreventExitStatus): both need the operator.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from streamer import LIVE_OFF, REFUSED  # noqa: E402

HERE = Path(__file__).resolve().parent
HOUSE = "house"
HOUSE_PODS = ("doom-server", "doom-bot-a", "doom-bot-b", "doom-watch-house", "doom-watch-house-b")   # a spectator per robot (#120)
BACKOFF_MIN, BACKOFF_MAX = 5.0, 300.0
SYNC_TIMEOUT = 120   # #152: a sync longer than this (the engine's lock held by a long job) is cut; the next check tries again
BEHIND_RETRY = 600.0   # #207: robots or views that `house start` left on the old version (a brain that does not read): tried again after this
HEALTHY_SECONDS = 60.0   # a streamer that lived this long earns the short pause again


class Unknown(Exception):
    """The cluster did not answer a read: nothing is decided from it."""


class Auto:
    def __init__(self, a, run=None, spawn=None, sleep=time.sleep, clock=time.monotonic, say=None):
        self.a = a
        self.run_cmd = run or self._run
        self.spawn = spawn or self._spawn
        self.sleep, self.clock = sleep, clock
        self.behind = []   # #207: what the match left on an older version, to start again now
        self.tried, self.try_again = None, 0.0   # the version and the pods of the last try, and when the same ones are tried again
        self.team = False   # #133: whether the match that runs is a team match
        self.say = say or (lambda m: print(f"autolive: {m}", file=sys.stderr, flush=True))
        self.child = None
        self.backoff = BACKOFF_MIN
        self.next_start = 0.0
        self.refused = False
        self.started_at = 0.0
        self.last = None   # the last thing said about the cluster, so the log says each change once
        self.synced, self.house_runs, self.sync_err = set(), False, None   # #152: the previous sync's lines; does the house run this check

    # --- the host -------------------------------------------------------------------------------------------------------
    def _env(self) -> dict:
        keep = {k: v for k, v in os.environ.items() if k.startswith("EMESH_") or k in ("POOL_CONFIG", "RUNTIME", "INCUS_PROJECT", "HOME")}
        return {**keep, "EMESH_STATE": self.a.state, "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")}

    def _run(self, argv: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
        # its own process group, killed whole at the timeout: kc is a shell over incus exec and kubectl, which would be left behind
        p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self._env(), start_new_session=True)
        try:
            out, err = p.communicate(timeout=timeout)
        except BaseException:   # a timeout, or this unit stopped (SIGTERM, Ctrl-C): nothing of the child is left behind
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.communicate()
            raise
        return subprocess.CompletedProcess(argv, p.returncode, out, err)

    def _spawn(self) -> subprocess.Popen:
        argv = [sys.executable, str(HERE / "streamer.py"), "run", "--url", self.a.url, "--token-file", self.token_file(),
                "--mesh", self.a.mesh, "--state", self.a.state] + (["--cacert", self.a.cacert] if self.a.cacert else [])
        return subprocess.Popen(argv, env=self._env())   # its stderr is this unit's: one journal

    def kc(self) -> str:
        return str(Path(self.a.mesh).parent / "kc")

    def house_dir(self) -> Path:
        return Path(self.a.state) / "house"

    def switched_off(self) -> bool:
        return (Path(self.a.state) / LIVE_OFF).exists()

    def token_file(self) -> str:
        return str(Path(self.a.state) / "page" / "stream.token")

    def cluster_up(self) -> bool:
        try:
            r = self.run_cmd([self.kc(), "get", "--raw", "/readyz"], timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            return False
        return r.returncode == 0 and r.stdout.strip() == "ok"

    def house_pods(self) -> list[str] | None:
        """The house's pods by name, or None when there is no house (the operator never made it). Raises Unknown when the cluster does
        not answer the reads: a slow API server is not "every pod is missing", and starts nothing."""
        try:
            ns = self.run_cmd([self.kc(), "get", "namespace", HOUSE, "--ignore-not-found", "-o", "name"], timeout=30)
            if ns.returncode != 0:
                raise Unknown()
            if not ns.stdout.strip():
                return None
            r = self.run_cmd([self.kc(), "get", "pods", "-n", HOUSE, "-o", "json"], timeout=30)
            items = json.loads(r.stdout).get("items", []) if r.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError):
            raise Unknown() from None
        if not isinstance(items, list):
            raise Unknown()
        def name(i: dict) -> str:   # the match's pod under Agones (#207) has a name of its own each time: it is the server
            md = i.get("metadata", {})
            under = (md.get("labels") or {}).get("agones.dev/role") == "gameserver" and not md.get("deletionTimestamp")
            return "doom-server" if under else md.get("name", "")
        items = [i for i in items if isinstance(i, dict)]
        self.team = any(name(i) == "doom-server" and "GAME=team" in json.dumps(i.get("spec") or {}) for i in items)
        self.behind = self.to_follow([(name(i), i) for i in items])
        return [name(i) for i in items]

    def to_follow(self, pods: list) -> list[str]:
        """What `house start` can bring to the match's version now. It works on this checkout's version: when the match is on another one, a
        start would change the match, which is the host's to ask for. And the same pods are not tried again at every check."""
        names, match = self.left_behind(pods)
        if not names or ((match, names) == self.tried and self.clock() < self.try_again):
            return []
        try:
            r = self.run_cmd([str(Path(self.a.mesh).parent / "doom" / "build.sh"), "--name"], timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return []
        if r.returncode != 0 or r.stdout.strip() != match:
            return []
        self.tried, self.try_again = (match, names), self.clock() + BEHIND_RETRY
        return names

    @staticmethod
    def left_behind(pods: list) -> tuple[list[str], str]:
        """#207: under Agones a new version of the match takes over by itself, once nobody plays; the robots and views on another image than
        the match's, and that image. A plain pod's match changes only with a stop: nothing is behind it."""
        def image(i: dict) -> str:
            return ((i.get("spec") or {}).get("containers") or [{}])[0].get("image", "")
        match = {image(i) for n, i in pods if n == "doom-server" and i["metadata"].get("name") != n}
        if len(match) != 1:
            return [], ""
        return [n for n, i in pods if re.fullmatch(r"doom-(bot-[abcd]|watch-house(-[bcd])?)", n) and image(i) not in match], match.pop()

    # --- one pass -------------------------------------------------------------------------------------------------------
    def tell(self, what: str) -> None:
        if what != self.last:
            self.say(what)
            self.last = what

    def sync(self) -> None:
        """#152: the parties and the players' views now (`mesh host house sync`). Only what changed is said: a line the previous sync
        printed too (a server that keeps not answering, #148) is not said again, nor a failure that stays the same."""
        try:
            r = self.run_cmd([self.a.mesh, "host", "house", "sync"], timeout=SYNC_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as e:
            self.sync_failed(f"house sync failed: {e}")
            return
        lines = (r.stdout or "").strip().splitlines()
        for line in lines:
            if line not in self.synced:
                self.say(line)
        self.synced = set(lines)
        self.sync_failed(None if r.returncode == 0 else
                         f"house sync: exit {r.returncode}" + (f": {r.stderr.strip().splitlines()[-1]}" if (r.stderr or "").strip() else ""))

    def sync_failed(self, why: str | None) -> None:
        if why is not None and why != self.sync_err:
            self.say(why)
        self.sync_err = why

    def ensure_house(self) -> None:
        try:
            pods = self.house_pods()
        except Unknown:
            self.tell("the cluster answers, but not about the house now; nothing started")
            return
        if pods is None:
            self.tell("the cluster is up, but there is no house (the operator runs mesh host house init once); nothing to show")
            return
        missing = [p for p in HOUSE_PODS if p not in pods]
        if self.team:   # #133: the server that runs says whether there are red robots
            missing += [p for p in ("doom-bot-c", "doom-bot-d") if p not in pods]
        if not missing and not self.behind:
            self.tell("the cluster is up and the house match runs")
            self.house_runs = True
            return
        self.say(f"the house misses {', '.join(missing)}: mesh host house start" if missing else
                 f"the match runs this version, {', '.join(self.behind)} another: mesh host house start")
        try:
            r = self.run_cmd([self.a.mesh, "host", "house", "start"], timeout=600)
            self.say((r.stdout or r.stderr).strip().splitlines()[-1] if (r.stdout or r.stderr).strip() else f"house start: exit {r.returncode}")
        except (OSError, subprocess.TimeoutExpired) as e:
            self.say(f"house start failed: {e}")
            return
        self.house_runs = True

    def ensure_streamer(self) -> None:
        if self.refused:
            return
        if self.switched_off():
            if self.child is not None:
                self.stop()
            self.tell("the live switch is off: no streamer (mesh host live on, or the console's live-on)")
            self.next_start, self.backoff = 0.0, BACKOFF_MIN
            return
        if self.child is not None:
            code = self.child.poll()
            if code is None:
                return
            self.child = None
            if code == REFUSED:
                self.refused = True
                self.say("the page refused the stream token: not starting the streamer again (page-server.sh stream-token)")
                return
            self.say(f"the streamer stopped (exit {code}); again in {int(self.backoff)} s")
            self.next_start = self.clock() + self.backoff
            self.backoff = min(self.backoff * 2, BACKOFF_MAX)
            return
        if self.clock() < self.next_start:
            return
        self.child = self.spawn()
        self.started_at = self.clock()
        self.write_pid(self.child.pid)
        self.say("the streamer started")

    def step(self) -> None:
        self.house_runs = False
        if self.cluster_up():
            self.ensure_house()
        else:
            self.tell("the cluster does not answer: the page goes offline by itself (no frames); waiting")
        self.ensure_streamer()
        if self.house_runs:   # after the streamer (#153 review): a sync waiting on the engine's lock never delays a restart or live on
            self.sync()
        if self.child is not None and self.child.poll() is None and self.clock() - self.started_at >= HEALTHY_SECONDS:
            self.backoff = BACKOFF_MIN

    def write_pid(self, pid: int | None) -> None:
        f = self.house_dir() / "streamer.pid"
        try:
            if pid is None:
                f.unlink(missing_ok=True)
            else:
                f.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                f.write_text(f"{pid}\n")
        except OSError:
            pass

    def stop(self) -> None:
        if self.child is not None and self.child.poll() is None:
            self.child.terminate()   # the streamer tells the page offline on SIGTERM
            try:
                self.child.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.child.kill()
        if self.child is not None:
            self.write_pid(None)
        self.child = None

    def loop(self, once: bool = False) -> int:
        try:
            while True:
                self.step()
                if once:
                    return 0
                if self.refused:
                    return REFUSED
                self.sleep(self.a.check)
        finally:
            self.stop()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["run"])
    ap.add_argument("--url", required=True)
    ap.add_argument("--cacert")
    ap.add_argument("--mesh", default=str(HERE.parent / "mesh"))
    ap.add_argument("--state", default=str(HERE.parent / ".state"))
    ap.add_argument("--check", type=float, default=30.0)
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args(argv)
    if not re.fullmatch(r"https?://[A-Za-z0-9.:\[\]-]+(/[A-Za-z0-9._~/-]*)?", a.url):
        print("--url: http(s)://host[:port][/path]", file=sys.stderr)
        return 2
    if a.url.startswith("http://") and not re.match(r"http://(127\.0\.0\.1|localhost|\[::1\])(:|/|$)", a.url):
        print("--url: https, except on this machine's loopback (the stream token never crosses a network in clear)", file=sys.stderr)
        return 2
    if a.check < 5:
        print("--check: at least 5 seconds", file=sys.stderr)
        return 2
    auto = Auto(a)
    if not Path(auto.token_file()).is_file():
        print(f"no stream token at {auto.token_file()}: poc/page/page-server.sh stream-token --ssh ... makes it", file=sys.stderr)
        return 2

    def bye(*_):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, bye)
    signal.signal(signal.SIGINT, bye)
    return auto.loop(once=a.once)


if __name__ == "__main__":
    sys.exit(main())
