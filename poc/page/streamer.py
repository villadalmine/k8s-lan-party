#!/usr/bin/env python3
"""The streamer: the host's side of the live page (docs/LIVE-PAGE.md L3, #113). It runs on the host, next to `mesh`, and only ever
connects **out** to the page, like the puller.

It reads the house match's spectators (`doom-watch-house`, `doom-watch-house-b`, ... in the namespace `house`, on the host's own machine;
one per player it follows, #120) the way the host console reads its views (`watcher.Tap`: one `kubectl exec -i`, the pod's secret on
stdin) and pushes each frame to the page with the **stream token** (`POST /api/v1/live/frame?view=N`, `Authorization: Bearer`, the
followed player's in-game name in `X-Live-View-Name`), at most --fps a second for each view. Which views there are, and whom each follows,
it reads from the pods themselves (their command line) every --check seconds: never from the page. It never pulls anything from the page and the page
never connects to it. Every --check seconds it asks `mesh host admission-status --json`: with panic on (or that read failing) it tells
the page `offline` (`POST /api/v1/live/offline`) and sends nothing until that changes (LV06). The live switch does the same: while
`<state>/live.off` exists (`mesh host live off`, the console's `live-off`) it is offline, whoever started it (#119). The stream token can only push pictures
(LV10): it is not the puller's, and the page keeps only its SHA-256 (`page.py set-stream-hash`).

    streamer.py --url https://page.example.org --token-file FILE [--cacert FILE] [--mesh poc/mesh] [--state poc/.state]
                [--fps 2] [--check 10] [--once] run

Exit codes: 0 stopped (SIGTERM, or --once done); 2 bad arguments; 4 the page refused the token (fix it, then start again). Not 1: that
is what Python exits with on any crash, and autolive.py starts a crashed streamer again but never a refused one.
"""
from __future__ import annotations

import argparse
import json
import threading
import os
import re
import signal
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DRIVE_KEYS = ("up", "down", "left", "right", "fire", "use", "strafe-left", "strafe-right")   # drive.py's list, checked again here (#122)
DRIVE_ROBOTS = {"robot-a": "doom-bot-a", "robot-b": "doom-bot-b"}
DRIVE_REFRESH = 0.5     # a driven robot's set, empty too, is written again this often: older than 1.5 s, the robot plays on its own
DRIVE_PULL = 0.5        # a page that does not hold the pull (no `version` in its answer) is asked at most this often
DRIVE_WAIT_IDLE = 8.0   # #172: the page holds the pull open until the keys change, or this long (under Caddy's 15 s answer timeout)
DRIVE_GAP = 0.3         # #172: at least this between two pulls even from a holding page (its limit: 4 pulls a second)
DRIVE_WAIT_HELD = 0.5   # while keys are held the pull comes back this often anyway: the robot's file is refreshed (fresh = 1.5 s)
DRIVE_WAIT_DRIVEN = 0.5  # driven with no key held: the empty set is written again as often, so the robot waits for its driver (and #177: the map)
DRIVE_CHECK = 2.0       # while someone drives, panic and the house's state are read this often (not every --check)
LIVE_OFF = "live.off"   # the live switch, in the state directory (not under house/: it outlives `house down`)
REFUSED = 4
sys.path.insert(0, str(HERE.parent))
import watcher  # noqa: E402

HOUSE, POD = "house", "doom-watch-house"
VIEW_POD = re.compile(r"doom-watch-house(?:-([bcd]))?")   # the house's spectators; a pod's view is fixed by its name: none 0, -b 1, -c 2, -d 3
MAX_VIEWS = 4                                              # the page's live_max_views
ROBOT = re.compile(r"robot-[a-z]")                         # views 0 and 1 (doom-watch-house, -b) follow the house's robots
NICK = re.compile(r"[a-z][a-z0-9-]{1,14}")                 # views 2 and 3 (-c, -d) follow a player who accepted the house, by nickname (#120)
NOT_A_NICK = re.compile(r"(?:robot|watch)-.*|host|house|lh|cp|n1|n2")


class Stop(Exception):
    pass


def views_of(items: list) -> list[tuple[int, str, str]]:
    """(view, pod, followed player) of the house's running spectators. A view's number comes from its pod's name, never its place in
    the list: a spectator that is down leaves its view empty, it never moves another player's eyes under its caption. The followed
    player is the spectator's own argument (pod.sh watcher: watch-client.sh <server> <port> <follow> <watcher>): a house robot in views 0
    and 1, a player's nickname in views 2 and 3 (the host makes those only for players who accepted the house, poc/mesh)."""
    out = []
    for it in items:
        name = (it.get("metadata") or {}).get("name", "")
        cmd = (((it.get("spec") or {}).get("containers") or [{}])[0].get("command") or [])
        m = VIEW_POD.fullmatch(name)
        if not m or (it.get("status") or {}).get("phase") != "Running" or len(cmd) < 4 or (it.get("metadata") or {}).get("deletionTimestamp"):
            continue
        view, follow = ("-bcd".index(m.group(1)) if m.group(1) else 0), str(cmd[3])
        if not (ROBOT.fullmatch(follow) if view < 2 else NICK.fullmatch(follow) and not NOT_A_NICK.fullmatch(follow)):
            continue
        out.append((view, name, follow))
    return sorted(out)


class KeyChannel:
    """#172: one long-lived `kubectl exec -i` into a robot's pod. Each line written on its stdin is one held set (JSON); the pod's shell
    writes it to /tmp/drive (a new file, renamed: the brain never reads half of it). The JSON goes on stdin, never in a command line.
    #177: the same channel brings back where the robot is (/tmp/where.json, written by its brain), a line every half second: no exec more.
    A file older than 3 s is not sent: a session that ended or a game that stopped has no place."""

    SCRIPT = '(while :; do [ -z "$(find /tmp/where.json -newermt "-3 seconds" 2>/dev/null)" ] || cat /tmp/where.json 2>/dev/null; echo || exit; sleep 0.5; done) & w=$!; trap "kill $w" EXIT; ' \
             'while IFS= read -r l; do printf "%s\\n" "$l" > /tmp/drive.new && mv /tmp/drive.new /tmp/drive; done'

    def __init__(self, kc: str, pod: str, popen=subprocess.Popen, clock=time.monotonic):
        self.clock, self.said = clock, None   # (when, the thousandths of the map's picture across and down, the heading)
        try:
            self.p = popen([kc, "exec", "-i", "-n", HOUSE, pod, "--", "sh", "-c", self.SCRIPT], stdin=subprocess.PIPE,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        except OSError:
            self.p = None
        if getattr(self.p, "stdout", None) is not None:
            threading.Thread(target=self._read, args=(self.p.stdout,), daemon=True).start()

    def _read(self, out) -> None:
        try:
            for line in out:
                if not line.strip():
                    continue
                try:
                    w = json.loads(line[:500])
                    now, at = self.clock(), tuple(int(w[k]) for k in ("px", "py", "deg"))
                except (ValueError, KeyError, TypeError):
                    continue
                if 0 <= at[0] <= 1000 and 0 <= at[1] <= 1000 and 0 <= at[2] < 360:
                    self.said = (now, *at)
        except (OSError, ValueError):   # the channel was closed
            pass

    def where(self) -> tuple | None:
        """The robot's place on the map's picture and its heading, when it said so in the last 3 seconds."""
        s = self.said
        return s[1:] if s is not None and self.clock() - s[0] <= 3 else None

    def alive(self) -> bool:
        return self.p is not None and self.p.poll() is None

    def send(self, line: str) -> bool:
        if not self.alive():
            return False
        try:
            self.p.stdin.write(line.replace("\n", " ") + "\n")
            self.p.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def close(self) -> None:
        if self.p is not None:
            try:
                self.p.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                self.p.terminate()
                self.p.wait(timeout=0.5)
            except (OSError, subprocess.TimeoutExpired):
                self.p.kill()
            self.p = None


class Streamer:
    def __init__(self, a, fetch=None, gate=None, players=None, post=None, sleep=time.sleep, clock=time.monotonic, views=None,
                 get=None, hand=None, house_open=None):
        self.a = a
        token = Path(a.token_file).read_text().strip()
        if not re.fullmatch(r"[A-Za-z0-9._~-]{32,128}", token):
            raise SystemExit("the stream token file must hold one token (32 to 128 characters: letters, digits, . _ ~ -)")
        self.token = token
        self.fetch = fetch or self._tap_fetch
        self.gate = gate or self._gate
        self.players = players or self._players
        self.post = post or self._post
        self.views = views or self._views
        self.get, self.hand, self.house_open = get or self._get, hand or self._hand, house_open or self._house_open
        self.shown: list[tuple[int, str, str]] = []   # (view, pod, followed player), read every --check seconds
        self.taps: dict[str, watcher.Tap] = {}
        self.sleep, self.clock = sleep, clock
        self.on_air = None     # None: not said yet; True: frames going; False: the page was told offline
        self.n_players = 0
        self.sent = self.failed = 0
        self.driven: dict[str, tuple[tuple, float]] = {}   # #122: robot -> (keys written, when), so only changes and refreshes go out
        self.drive_open = self.drive_said_open = False
        self.drive_holds, self.drive_version = False, None   # #172: whether the page holds the pull, and the version it last said
        self.channels: dict[str, "KeyChannel"] = {}
        self.hand_lock = threading.RLock()   # also guards driven and channels, shared by the two threads   # the drive thread and the frame loop (which lets go at once on a stop) both hand keys
        self.blocked = None
        self.drive_error: str | None = None
        self.drive_pulled = -1e18

    # --- the host -------------------------------------------------------------------------------------------------------
    def _mesh(self, *args: str, timeout: int = 60) -> subprocess.CompletedProcess:
        keep = {k: v for k, v in os.environ.items() if k.startswith("EMESH_") or k in ("POOL_CONFIG", "RUNTIME", "INCUS_PROJECT", "HOME")}
        return subprocess.run([self.a.mesh, "host", *args], capture_output=True, text=True, timeout=timeout,
                              env={**keep, "EMESH_STATE": self.a.state, "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin")})

    def _gate(self) -> str | None:
        """None when the house may be on the air; else the reason it may not (the live switch, panic, or the host's tools fail)."""
        if (Path(self.a.state) / LIVE_OFF).exists():   # read first and locally: off holds even when the engine is busy or down
            return "the live switch is off"
        try:
            r = self._mesh("admission-status", "--json")
            st = json.loads(r.stdout) if r.returncode == 0 else None
        except (OSError, ValueError, subprocess.TimeoutExpired):
            st = None
        if not isinstance(st, dict):
            return "the host's status could not be read"
        if st.get("panic"):
            return "panic"
        return None

    def _players(self) -> int:
        """How many players are in the house match: its active parties (no names leave the host)."""
        try:
            r = self._mesh("party", "list", "--read-only", "--json")
            rows = json.loads(r.stdout) if r.returncode == 0 else []
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return 0
        return sum(1 for p in rows if isinstance(p, dict) and p.get("player") == HOUSE and str(p.get("status", "")).startswith("active"))

    def _views(self) -> list[tuple[int, str, str]] | None:
        """The house's spectators and the player each follows, from the pods: (view, pod, in-game name). Unreadable: None (kept as was)."""
        try:
            r = subprocess.run([str(Path(self.a.mesh).parent / "kc"), "get", "pods", "-n", HOUSE, "-o", "json"],
                               capture_output=True, text=True, timeout=30)
            if r.returncode != 0:
                return None
            items = json.loads(r.stdout).get("items", [])
        except (OSError, ValueError, subprocess.TimeoutExpired, AttributeError):
            return None
        return views_of(items)

    def _tap_fetch(self, pod: str = POD) -> bytes:
        if pod not in self.taps:
            self.taps[pod] = watcher.Tap(str(Path(self.a.mesh).parent / "kc"), pod, Path(self.a.state) / "house" / "spectator.token", HOUSE)
        return self.taps[pod].fetch()

    def _house_open(self) -> bool:
        try:
            r = subprocess.run([str(Path(self.a.mesh).parent / "kc"), "get", "namespace", HOUSE, "--ignore-not-found", "-o",
                                "jsonpath={.metadata.labels.edge-mesh/house-open}"], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return False
        return r.returncode == 0 and r.stdout.strip() == "yes"

    def _hand(self, robot: str, keys: list) -> bool:
        """#122: the keys a visitor holds, into that robot's pod (/tmp/drive, which its brain reads). #172: through one long-lived channel
        per robot (KeyChannel: one `kubectl exec -i`, a line per held set on its stdin), not an exec per change (0.7-1.2 s each); a channel
        that broke is opened again once, and a one-off exec is the last resort. Only the house's robots, only keys of the list."""
        pod = DRIVE_ROBOTS[robot]
        body = json.dumps({"hold": [k for k in keys if k in DRIVE_KEYS]})
        with self.hand_lock:
            if self._hand_locked(robot, pod, body):
                return True
        return self._hand_once(pod, body)   # outside the lock: a slow exec never holds a stop or the frames back

    def _hand_locked(self, robot: str, pod: str, body: str) -> bool:
        for _ in range(2):
            ch = self.channels.get(robot)
            if ch is None or not ch.alive():
                if ch is not None:
                    ch.close()
                ch = self.channels[robot] = KeyChannel(str(Path(self.a.mesh).parent / "kc"), pod)
            if ch.send(body):
                return True
            ch.close()
            self.channels.pop(robot, None)
        return False

    def _hand_once(self, pod: str, body: str) -> bool:
        try:
            r = subprocess.run([str(Path(self.a.mesh).parent / "kc"), "exec", "-i", "-n", HOUSE, pod, "--", "sh", "-c",
                                "cat > /tmp/drive.new && mv /tmp/drive.new /tmp/drive"], input=body, capture_output=True, text=True,
                               timeout=3)   # short: a hung exec must not stop the frames; the robot drops stale keys by itself
        except (OSError, subprocess.TimeoutExpired):
            return False
        return r.returncode == 0

    # --- the page -------------------------------------------------------------------------------------------------------
    def _get(self, path: str, timeout: float = 10) -> tuple[int, dict | None]:
        req = urllib.request.Request(self.a.url.rstrip("/") + path, method="GET", headers={"Authorization": f"Bearer {self.token}"})
        ctx = ssl.create_default_context(cafile=self.a.cacert) if self.a.url.startswith("https://") else None
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                return r.status, json.loads(r.read(65536) or b"null")
        except urllib.error.HTTPError as e:
            return e.code, None
        except (urllib.error.URLError, OSError, ValueError):
            return 0, None

    def _post(self, path: str, body: bytes, players: int, name: str | None = None) -> int:
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "image/jpeg", "X-Live-Players": str(min(players, 99))}
        if name:
            headers["X-Live-View-Name"] = name
        req = urllib.request.Request(self.a.url.rstrip("/") + path, data=body, method="POST", headers=headers)
        ctx = ssl.create_default_context(cafile=self.a.cacert) if self.a.url.startswith("https://") else None
        try:
            with urllib.request.urlopen(req, timeout=15, context=ctx) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code
        except (urllib.error.URLError, OSError):
            return 0

    def offline(self, why: str) -> None:
        if self.on_air is not False:
            code = self.post("/api/v1/live/offline", b"", 0)
            if code == 401:
                raise Stop("the page refused the stream token")
            print(f"streamer: offline ({why})", file=sys.stderr)
            self.on_air = False

    def drive_step(self, open_: bool) -> None:
        """#122: pull the held keys (and tell the page whether driving is open), hand changes and refreshes to the robots. Closed: every
        robot that had keys gets none at once. While closed it asks the page once (to say so), then not again until it opens."""
        if not open_ and not self.drive_said_open:
            return
        now = self.clock()
        if open_ and now - self.drive_pulled < (DRIVE_GAP if self.drive_holds else DRIVE_PULL):
            return
        self.drive_pulled = now
        path = f"/api/v1/live/drive/state?open={1 if open_ else 0}"
        if open_ and self.drive_holds and self.drive_version is not None:   # #172: held until the keys change
            with self.hand_lock:
                held, driven = any(k for k, _ in self.driven.values()), bool(self.driven)
            wait = DRIVE_WAIT_HELD if held else DRIVE_WAIT_DRIVEN if driven else DRIVE_WAIT_IDLE
            path += f"&wait={wait:g}&since={self.drive_version}"
        if open_:   # #177: where each driven robot is, on the same pull
            with self.hand_lock:
                at = {r: self.channels[r].where() for r in self.driven if r in self.channels}
            said = ";".join(f"{r}:{w[0]},{w[1]},{w[2]}" for r, w in sorted(at.items()) if w)
            path += f"&at={said}" if said else ""
        code, body = self.get(path)
        if code == 401:
            raise Stop("the page refused the stream token")
        robots = body.get("robots") if code == 200 and isinstance(body, dict) else None
        if not isinstance(robots, dict):
            robots = None
        if code == 200 and isinstance(body, dict):   # a page that answers with a version holds the pull (#172); an older one does not
            v = body.get("version")
            self.drive_holds, self.drive_version = isinstance(v, int), (v if isinstance(v, int) else None)
        else:   # refused, down, rate-limited: back to the plain poll (DRIVE_PULL apart), never a tight loop of requests
            self.drive_holds, self.drive_version = False, None
        now = self.clock()
        if open_:
            if robots is None:   # the page did not answer well this time: keys stay as written; the robot drops them after 1.5 s
                return
            self.drive_said_open = True
        else:   # closed: the robots let go now, whatever the page answered; "closed" is said again until the page has heard it
            self.drive_said_open, robots = robots is None, None
        want = {r: tuple(sorted(k for k in (x.get("hold") or []) if k in DRIVE_KEYS))   # only keys of the list, whatever the page says
                for r, x in (robots or {}).items() if r in DRIVE_ROBOTS and isinstance(x, dict) and isinstance(x.get("hold") or [], list)}
        if robots is None:
            want = {}
        with self.hand_lock:
            if self.blocked:   # a stop came while this pull was out: the frame loop let go already; never hand keys again
                want = {}
            for robot in DRIVE_ROBOTS:
                keys = want.get(robot)
                had = self.driven.get(robot)
                if keys is None:
                    if had is not None and had[0]:
                        self.hand(robot, [])
                    self.driven.pop(robot, None)
                    continue
                if had is None or had[0] != keys or now - had[1] >= DRIVE_REFRESH:   # an empty set too: taken, it stands still
                    if self.hand(robot, list(keys)):
                        self.driven[robot] = (keys, now)

    # --- the checks (#180: off the frame loop) --------------------------------------------------------------------------
    def _checks(self, with_players: bool) -> dict:
        """Gate (panic, offline, the switch), the views, whether the house is open; the players' count when asked (slow: party list)."""
        blocked = self.gate()
        snap = {"blocked": blocked, "views": None, "open": False}
        if blocked is None:
            snap["views"] = self.views()
            snap["open"] = self.house_open()
        if with_players:
            snap["players"] = self.players() if blocked is None else 0
        return snap

    def _apply(self, snap: dict) -> None:
        """In the frame loop: take a check's results (the spectator channels belong to this loop)."""
        blocked = snap["blocked"]
        if "players" in snap:
            self.n_players = snap["players"]
        if blocked is None:
            seen = snap["views"]
            self.shown = self.shown if seen is None else seen   # a failed read keeps the views (and their channels) as they were
            for pod in set(self.taps) - {p for _, p, _ in self.shown}:   # a spectator gone: its channel closed
                self.taps.pop(pod).close()
        else:
            self.n_players = 0
        self.drive_open = blocked is None and snap["open"]   # #122: driving only while on the air and the house open
        if blocked:
            self.offline(blocked)
        self.blocked_now = blocked

    def _publish(self, snap: dict) -> None:
        """Only the safety thread makes a snapshot; the players' count, when there is one, is merged into it."""
        with self.check_lock:
            if self.players_n is not None:
                snap = dict(snap, players=self.players_n)
            self.snapshot, self.snapshot_seq = snap, self.snapshot_seq + 1

    def _check_loop(self) -> None:
        """The safety checks: every --check, every DRIVE_CHECK while someone drives (a stop reaches the robot within ~2 s)."""
        while not self.stopping:
            try:
                snap = self._checks(with_players=False)
                if snap["blocked"]:   # a stop reaches the robots from here, not after the frame loop's current push (up to 15 s)
                    with self.hand_lock:
                        self.blocked = snap["blocked"]
                        for robot in list(self.driven):
                            self.hand(robot, [])
                        self.driven.clear()
                self._publish(snap)
            except Exception as e:   # noqa: BLE001: a failed check is tried again; the frames go on
                print(f"streamer: checking: {e}", file=sys.stderr)
            started = time.monotonic()   # real time (a thread's wait); read again as it goes: driving shortens it to DRIVE_CHECK
            while not self.stopping and time.monotonic() - started < (min(self.a.check, DRIVE_CHECK) if self.driven else self.a.check):
                time.sleep(0.2)

    def _players_loop(self) -> None:
        """The players' count (party list: seconds), every --check, never in the way of the frames or of a stop."""
        while not self.stopping:
            try:
                n = self.players() if self.blocked_now is None else 0
                with self.check_lock:
                    self.players_n = n
                    if self.snapshot is not None:   # never the first snapshot: that is the gate's to make
                        self.snapshot, self.snapshot_seq = dict(self.snapshot, players=n), self.snapshot_seq + 1
            except Exception as e:   # noqa: BLE001
                print(f"streamer: counting players: {e}", file=sys.stderr)
            end = time.monotonic() + self.a.check
            while not self.stopping and time.monotonic() < end:
                time.sleep(0.2)

    def _wait_first_check(self) -> None:
        """Before the first frame: the first safety check (never a frame before the gate has said yes)."""
        while not self.stopping:
            with self.check_lock:
                if self.snapshot is not None:
                    return
            time.sleep(0.05)

    def _drive_loop(self) -> None:
        """#172: the drive pull in its own thread; a refused token stops the streamer (through drive_error, read by the main loop)."""
        while not self.stopping:
            try:
                before = self.drive_pulled
                self.drive_step(self.drive_open and not self.blocked)
                if self.drive_pulled == before:   # nothing asked (closed and said, or a page that does not hold): do not spin
                    time.sleep(0.25)
            except Stop as e:
                self.drive_error = str(e)
                return
            except Exception as e:   # noqa: BLE001: the frames go on; driving is tried again
                print(f"streamer: driving: {e}", file=sys.stderr)
                time.sleep(1)

    # --- the loop -------------------------------------------------------------------------------------------------------
    def step(self, only: set | None = None) -> None:
        """One frame of each view (or of `only`'s): read it from its spectator and push it. A frame a spectator cannot give is skipped,
        never invented."""
        for view, pod, name in self.shown:
            if only is not None and name not in only:
                continue
            try:
                frame = self.fetch(pod)
            except (watcher.NoFrame, RuntimeError, OSError, ValueError):
                self.failed += 1
                continue
            code = self.post(f"/api/v1/live/frame?view={view}", frame, self.n_players, name)
            if code == 401:
                raise Stop("the page refused the stream token")
            if code == 204:
                self.sent += 1
                if self.on_air is not True:
                    print("streamer: on the air", file=sys.stderr)
                self.on_air = True
            else:
                self.failed += 1

    def run(self, once: bool = False) -> int:
        period = 1.0 / max(0.2, min(2.0, self.a.fps))   # L5: never more than 2 frames a second
        next_check = 0.0
        blocked = None
        tick = 0
        drive = None
        self.stopping = False
        self.check_lock = threading.Lock()
        self.snapshot, self.snapshot_seq, self.blocked_now, self.players_n = None, 0, None, None
        checks = None
        seq = 0
        try:
            while True:
                now = self.clock()
                if once:   # one pass (the tests, --once): the checks inline, in order
                    if now >= next_check:
                        self._apply(self._checks(with_players=True))
                        blocked = self.blocked_now
                        next_check = now + self.a.check
                else:   # #180: the checks in their own threads (party list alone takes seconds): the frames never wait for them
                    if checks is None:
                        checks = [threading.Thread(target=self._check_loop, daemon=True),
                                  threading.Thread(target=self._players_loop, daemon=True)]
                        for t in checks:
                            t.start()
                        self._wait_first_check()
                    with self.check_lock:
                        snap, fresh = self.snapshot, self.snapshot_seq != seq
                        seq = self.snapshot_seq
                    if fresh and snap is not None:
                        self._apply(snap)
                    blocked = self.blocked_now
                if self.driven and (Path(self.a.state) / LIVE_OFF).exists():   # the switch is local: read on every tick while driven
                    blocked = "the live switch is off"
                    self.offline(blocked)
                with self.hand_lock:
                    self.blocked = blocked
                    if blocked and self.driven:   # a stop reaches the robots now, not when the drive thread's held pull comes back
                        for robot in list(self.driven):
                            self.hand(robot, [])
                        self.driven.clear()
                if self.drive_error:
                    raise Stop(self.drive_error)
                if drive is None:   # #172: driving in its own thread, so a slow pull or exec never holds the frames back
                    drive = threading.Thread(target=self._drive_loop, daemon=True)
                    drive.start()
                # only a robot with keys held now goes faster, and only while the page's 8 pushes a second hold it (3 views: 2 + 2 + 4)
                with self.hand_lock:
                    driven = {r for r, (k, _) in self.driven.items() if k} if len(self.shown) <= 3 else set()
                if not blocked:   # #122: a driven robot's view at 4 frames a second, the others at --fps (L5)
                    if not driven or tick % max(1, round(4 * period)) == 0:
                        self.step()
                    else:
                        self.step(driven)
                tick += 1
                if once:
                    return 0
                self.sleep((min(period, 0.25) if driven else period) if not blocked else min(self.a.check, 5))
        except Stop as e:
            print(f"streamer: {e}", file=sys.stderr)
            return REFUSED
        finally:
            self.stopping = True
            if drive is not None:
                drive.join(timeout=12)   # a held pull comes back within its wait (at most 10 s)
            with self.hand_lock:
                for ch in list(self.channels.values()):
                    ch.close()
                self.channels.clear()
            for t in self.taps.values():
                t.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["run"])
    ap.add_argument("--url", required=True)
    ap.add_argument("--token-file", required=True)
    ap.add_argument("--cacert")
    ap.add_argument("--mesh", default=str(HERE.parent / "mesh"))
    ap.add_argument("--state", default=str(HERE.parent / ".state"))
    ap.add_argument("--fps", type=float, default=2.0)
    ap.add_argument("--check", type=float, default=10.0)
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args(argv)
    if not re.fullmatch(r"https?://[A-Za-z0-9.:\[\]-]+(/[A-Za-z0-9._~/-]*)?", a.url):
        print("--url: http(s)://host[:port][/path]", file=sys.stderr)
        return 2
    if a.url.startswith("http://") and not re.match(r"http://(127\.0\.0\.1|localhost|\[::1\])(:|/|$)", a.url):
        print("--url: https, except on this machine's loopback (the stream token never crosses a network in clear)", file=sys.stderr)
        return 2
    s = Streamer(a)

    def bye(*_):
        try:
            s.offline("the streamer stopped")
        except Stop:
            pass
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, bye)
    return s.run(once=a.once)


if __name__ == "__main__":
    sys.exit(main())
