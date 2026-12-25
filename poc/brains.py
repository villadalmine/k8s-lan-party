#!/usr/bin/env python3
"""The house robots' brains (#129, part of #128): which brain each robot plays with, from poc/brains.yaml and the host's choice.

    brains.py check  [--config poc/brains.yaml]                         the file is valid (exit 0) or why not (exit 2)
    brains.py robots [--config ...] [--state <EMESH_STATE>] [--json]    each robot and its profile (the effective choice)
    brains.py set    --state <EMESH_STATE> <robot> <profile> [--config ...]   the host's choice, kept in <state>/house/brains.json
    brains.py profile-of [--config ...] [--state ...] <robot>          one word: what `mesh host house start` gives that robot
    brains.py status --brains <robots --json> --pods <kubectl get pods -o json> --log <the house server's log> [--json]
                                                                        each robot: profile, level, pod, brain it runs, frags, deaths

A profile may carry a difficulty (#190): tactical:easy, tactical:normal; none said is hard. It is how soon the robot reacts and how exact its
hand is (poc/doom/brain.py: SKILLS), never its health or damage; only the brains that aim have one.

The effective profile of a robot: HOUSE_BRAIN_A / HOUSE_BRAIN_B (robot-a / robot-b) when set, else the host's choice in the state, else
the file's. Only profiles the robot's brain runs (poc/doom/brain.py: RUNS) are accepted; the ladder's next levels (#130-#138) join
this list as they are built. A level above 4 asks a language model through the house's gateway (poc/llm.yaml, #137); without one it plays as `tactical`.
Standard library only: a small strict reader for this file's two-level shape (no general YAML).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROBOTS = ("robot-a", "robot-b")                      # the house's robots (poc/doom/pod.sh bot a, b)
ENV = {"robot-a": "HOUSE_BRAIN_A", "robot-b": "HOUSE_BRAIN_B"}
RUNS = ("random", "pattern", "reflex", "tactical", "team", "detector", "strategist")   # what poc/doom/brain.py runs today
PROFILE_KEYS = {"level": int, "perception": str, "decision": str, "fps": int}
PERCEPTION = ("none", "screen", "screen-and-status-bar", "detector")
DECISION = ("random", "pattern", "rules", "state-machine", "language-model")
SKILLS = ("easy", "normal", "hard")                    # #190, poc/doom/brain.py: SKILLS
SKILLED = ("tactical", "team", "detector", "strategist")
NAME = re.compile(r"^[a-z][a-z0-9-]{0,30}$")


class BrainsError(Exception):
    pass


def _scalar(v: str):
    v = v.strip()
    if re.fullmatch(r"-?[0-9]+", v):
        return int(v)
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        return v[1:-1]
    return v


def parse(text: str) -> dict:
    """profiles: {name: {key: value}} and robots: {robot: profile}; two levels of two-space indents, # comments."""
    out: dict = {}
    top = sub = None
    for n, raw in enumerate(text.splitlines(), 1):
        line = re.sub(r"\s+#.*$", "", raw) if not raw.lstrip().startswith("#") else ""
        if not line.strip():
            continue
        ind = len(line) - len(line.lstrip(" "))
        m = re.fullmatch(r"\s*([a-z][a-z0-9_-]*):(?:\s+(.*)|\s*)", line)
        if not m or "\t" in raw:
            raise BrainsError(f"line {n}: not `key: value`")
        key, val = m.group(1), (m.group(2) or "").strip()
        if ind == 0:
            if val:
                raise BrainsError(f"line {n}: {key} takes a block below it")
            if key in out:
                raise BrainsError(f"line {n}: {key} twice")
            top, sub = key, None
            out[key] = {}
        elif ind == 2 and top is not None:
            if key in out[top]:
                raise BrainsError(f"line {n}: {key} twice under {top}")
            if val:
                out[top][key], sub = _scalar(val), None
            else:
                out[top][key], sub = {}, key
        elif ind == 4 and top is not None and sub is not None and val:
            if key in out[top][sub]:
                raise BrainsError(f"line {n}: {key} twice under {sub}")
            out[top][sub][key] = _scalar(val)
        else:
            raise BrainsError(f"line {n}: unexpected indentation")
    return out


def split(choice: str, profiles: dict) -> tuple[str, str]:
    """`tactical:easy` as (tactical, easy); hard when not said. BrainsError for a profile or a difficulty that is not one."""
    name, colon, skill = choice.partition(":")
    if name not in profiles:
        raise BrainsError(f"no profile {name} (brains.yaml has {', '.join(profiles)})")
    if colon and (skill not in SKILLS or name not in SKILLED):
        raise BrainsError(f"{choice}: a difficulty is {', '.join(SKILLS)}, for {' or '.join(SKILLED)}")
    return name, skill or "hard"


def validate(cfg: dict) -> dict:
    unknown = set(cfg) - {"profiles", "robots"}
    if unknown:
        raise BrainsError(f"unknown key: {', '.join(sorted(unknown))}")
    profiles, robots = cfg.get("profiles") or {}, cfg.get("robots") or {}
    if not profiles or not robots:
        raise BrainsError("profiles and robots are both needed")
    for name, p in profiles.items():
        if not NAME.match(name) or not isinstance(p, dict):
            raise BrainsError(f"profile {name}: a name and a block")
        extra = set(p) - set(PROFILE_KEYS)
        if extra:
            raise BrainsError(f"profile {name}: unknown key {', '.join(sorted(extra))}")
        for k in ("level", "perception", "decision"):
            if k not in p:
                raise BrainsError(f"profile {name}: {k} is needed")
        for k, t in PROFILE_KEYS.items():
            if k in p and not isinstance(p[k], t):
                raise BrainsError(f"profile {name}: {k} must be {'a number' if t is int else 'a word'}")
        if name not in RUNS:
            raise BrainsError(f"profile {name}: the robot's brain does not run it yet (it runs {', '.join(RUNS)})")
        if (p["level"] > 4) != (p["decision"] == "language-model"):
            raise BrainsError(f"profile {name}: a level above 4 is one a language model decides, through the house's gateway (docs/AI-GATEWAY.md)")
        if p["level"] < 0:
            raise BrainsError(f"profile {name}: level from 0")
        if p["decision"] not in DECISION:
            raise BrainsError(f"profile {name}: decision is one of {', '.join(DECISION)}")
        if p["perception"] not in PERCEPTION:
            raise BrainsError(f"profile {name}: perception is one of {', '.join(PERCEPTION)}")
        if "fps" in p and not 1 <= p["fps"] <= 10:
            raise BrainsError(f"profile {name}: fps from 1 to 10")
    for robot in ROBOTS:
        if robot not in robots:
            raise BrainsError(f"robot {robot}: every house robot needs a profile")
    for robot, prof in robots.items():
        if not isinstance(prof, str):
            raise BrainsError(f"robot {robot}: a profile's name, on the same line")
        if robot not in ROBOTS:
            raise BrainsError(f"robot {robot}: the house's robots are {', '.join(ROBOTS)}")
        try:
            split(prof, profiles)
        except BrainsError as e:
            raise BrainsError(f"robot {robot}: {e}") from None
    return cfg


def load(path: str | Path) -> dict:
    try:
        return validate(parse(Path(path).read_text()))
    except OSError as e:
        raise BrainsError(f"cannot read {path}: {e.strerror}") from None


def choices(state: str | Path | None) -> dict:
    if not state:
        return {}
    try:
        data = json.loads((Path(state) / "house" / "brains.json").read_text())
        return {r: p for r, p in data.items() if r in ROBOTS and isinstance(p, str)} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def known(choice: str, cfg: dict) -> bool:
    try:
        split(choice, cfg["profiles"])
    except BrainsError:
        return False
    return True


def mode(state: str | Path | None) -> str:
    """#133: the house's match, `dm` or `team` (mesh host house mode), kept in the state."""
    try:
        m = (Path(state) / "house" / "mode").read_text().strip() if state else "dm"
    except OSError:
        return "dm"
    return m if m in ("dm", "team") else "dm"


def effective(cfg: dict, state=None, env=None, match: str | None = None) -> dict:
    """{robot: (profile, where it comes from)}: env, the host's choice, or the file; in a team match (#133) `team` before the file's. `match`: the one that
    runs, when the caller knows it (the state says the next one)."""
    env = os.environ if env is None else env
    chosen = choices(state)
    out = {}
    for robot in ROBOTS:
        if env.get(ENV[robot]):
            out[robot] = (env[ENV[robot]].removesuffix(":hard"), ENV[robot])
        elif robot in chosen and known(chosen[robot], cfg):
            out[robot] = (chosen[robot], "the host's choice")
        elif (match or mode(state)) == "team" and "team" in cfg["profiles"]:
            out[robot] = ("team", "the team match")
        else:
            out[robot] = (cfg["robots"].get(robot, "reflex").removesuffix(":hard"), "brains.yaml")
    return out


def set_choice(state: str | Path, robot: str, profile: str, cfg: dict) -> None:
    if robot not in ROBOTS:
        raise BrainsError(f"the house's robots are {', '.join(ROBOTS)}")
    split(profile, cfg["profiles"])
    d = Path(state) / "house"
    d.mkdir(parents=True, exist_ok=True)
    data = choices(state)
    data[robot] = profile
    fd, tmp = tempfile.mkstemp(dir=str(d), prefix=".brains.")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, sort_keys=True)
    os.replace(tmp, d / "brains.json")


LINE = re.compile(r"^(?:\[[0-9:]+\] )?(.*)$")
NOT_OBIT = re.compile(r" (has connected|joined the game|disconnected|is trying to connect|has left|is now (playing|spectating)|timed out|"
                      r"became a spectator|was kicked|changed .* name to|switched to the|has joined the|tried to cheat)")


def score(log: str, robot: str) -> tuple[int, int]:
    """(frags, deaths) of an in-game name from Odamex's obituaries in the server's log (chat lines are not obituaries). A kill names the
    killer as "<killer>'s <weapon>" (was shot by, chewed on, rode, almost dodged) or ends "by <killer>."; a death starts with the name."""
    frags = deaths = 0
    kill = re.compile(rf"(^| ){re.escape(robot)}'s |by {re.escape(robot)}\.$")
    for raw in log.splitlines():
        line = LINE.match(raw).group(1).strip()
        if not line or line[0] in "<[" or NOT_OBIT.search(line) or FRIENDLY.fullmatch(line):   # <CHAT>, <PRIVMSG>, [console]: what players type and robots say (#201) is no obituary
            continue
        if line.startswith(robot + " ") and not line.startswith(robot + "'s"):
            deaths += 1
        elif kill.search(line):
            frags += 1
    return frags, deaths


def tally(log: str, names: str) -> tuple[int, int, int, int]:
    """(frags, deaths, own rockets, teammates killed) of one robot under every name the server gave it (`robot-b,robot-b3`: a session begun
    while the old connection is still there gets a number). For the lab, which asks the robot's own client for them (joined.py)."""
    each = [(*score(log, n), stood_back(log, n), team_kills(log, n)) for n in sorted(set(filter(None, names.split(","))))]
    return tuple(map(sum, zip(*each))) if each else (0, 0, 0, 0)


def stood_back(log: str, robot: str) -> int:
    """#132: how often the robot killed itself with its own rocket: Odamex's obituary "<name> should have stood back." (the server's own
    line; a chat line starts with <CHAT> and is skipped). For judging a brain in the lab, never an input to one (fair: no server truth)."""
    n = 0
    for raw in log.splitlines():
        line = LINE.match(raw).group(1).strip()
        if line == f"{robot} should have stood back.":
            n += 1
    return n


FRIENDLY = re.compile(r"(\S+) (?:mows down a teammate|checks \S+ glasses|gets a frag for the other team|loses another friend)\.")


def team_kills(log: str, robot: str) -> int:
    """#133: how often the robot killed a teammate: Odamex's OB_FRIENDLY obituaries (they name the killer, never the one killed)."""
    n = 0
    for raw in log.splitlines():
        m = FRIENDLY.fullmatch(LINE.match(raw).group(1).strip())
        n += bool(m and m.group(1) == robot)
    return n


def session(log: str, robot: str) -> tuple[int, int] | None:
    """(frags, deaths) of the robot's current session, the server's own numbers: the last `playerlist` line naming it (#148's query)."""
    last = None
    for m in re.finditer(rf"^(?:\[[0-9:]+\] )?\(\d+\): {re.escape(robot)} +- \S+ - time:\d+ - ping:\d+ - frags:(-?\d+) - deaths:(\d+)$",
                         log, re.M):   # a line of the server's own; a chat line starts with <CHAT> and never matches
        last = (int(m.group(1)), int(m.group(2)))
    return last


def status(brains: list, pods: dict, log: str, levels: dict | None = None) -> list[dict]:
    by = {(i.get("metadata") or {}).get("name"): i for i in (pods.get("items") or []) if isinstance(i, dict)}
    rows = []
    for b in brains:
        pod = by.get("doom-bot-" + b["robot"].split("-")[-1]) or {}
        st = pod.get("status") or {}
        cmd = " ".join(((pod.get("spec") or {}).get("containers") or [{}])[0].get("command") or [])
        runs, skill = re.search(r"BRAIN=([a-z]+)", cmd), re.search(r"SKILL=([a-z]+)", cmd)
        name = runs.group(1) + (f":{skill.group(1)}" if skill else "") if runs else None   # as the host chooses it: hard is not said
        frags, deaths = score(log, b["robot"])
        now = session(log, b["robot"])
        rows.append({"robot": b["robot"], "profile": b["profile"], "level": b.get("level"), "from": b["from"],
                     "pod": "running" if st.get("phase") == "Running" else (st.get("phase") or "absent").lower(),
                     "runs": name, "frags": frags, "deaths": deaths,
                     "session_frags": now[0] if now else None, "session_deaths": now[1] if now else None,
                     "restarts": sum(c.get("restartCount", 0) for c in st.get("containerStatuses") or []),
                     # the level of the brain the pod RUNS (the panel counts this), not of the one chosen for its next start
                     "runs_level": (levels or {}).get(runs.group(1)) if runs else None})
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["check", "robots", "set", "profile-of", "status"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--config", default=str(HERE / "brains.yaml"))
    ap.add_argument("--state", default="")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--mode", choices=["dm", "team"], help="profile-of: the match that runs (#133)")
    ap.add_argument("--brains", default="")
    ap.add_argument("--pods", default="")
    ap.add_argument("--log", default="")
    a = ap.parse_args(argv)
    if a.cmd == "status":   # reads only the files it is given (mesh host bots makes them)
        try:
            try:
                levels = {n: p.get("level") for n, p in load(a.config)["profiles"].items()}
            except BrainsError:
                levels = {}
            rows = status(json.loads(Path(a.brains).read_text()), json.loads(Path(a.pods).read_text() or "{}"),
                          Path(a.log).read_text(errors="replace") if a.log else "", levels)
        except (OSError, ValueError) as e:
            print(f"brains: {e}", file=sys.stderr)
            return 2
        if a.json:
            print(json.dumps(rows, sort_keys=True))
        else:
            print(f"{'ROBOT':<9} {'PROFILE':<15} {'LEVEL':<5} {'POD':<8} {'RUNS':<15} {'NOW F/D':>8} {'LOG F/D':>9}  FROM")
            for r in rows:
                now = f"{r['session_frags']}/{r['session_deaths']}" if r["session_frags"] is not None else "-"
                print(f"{r['robot']:<9} {r['profile']:<15} {str(r['level']):<5} {r['pod']:<8} {str(r['runs'] or '-'):<15} {now:>8} "
                      f"{str(r['frags']) + '/' + str(r['deaths']):>9}  {r['from']}")
            print("NOW: this session, the server's own count; LOG: the obituaries in the server log's last 2 MB", file=sys.stderr)
            stale = [r["robot"] for r in rows if r["runs"] and r["runs"] != r["profile"]]
            if stale:
                print(f"{', '.join(stale)}: the pod still runs another brain; it changes when that robot starts again (mesh host bot-profile)",
                      file=sys.stderr)
        return 0
    try:
        cfg = load(a.config)
        if a.cmd == "check":
            print(f"brains.yaml: {len(cfg['profiles'])} profiles, {', '.join(f'{r} {p}' for r, p in cfg['robots'].items())}")
        elif a.cmd == "robots":
            eff = effective(cfg, a.state)
            rows = [{"robot": r, "profile": p, "from": w, **{k: v for k, v in cfg["profiles"].get(p.partition(":")[0], {}).items()}} for r, (p, w) in eff.items()]
            if a.json:
                print(json.dumps(rows, sort_keys=True))
            else:
                for x in rows:
                    print(f"{x['robot']:<9} {x['profile']:<15} level {x.get('level', '?')}  {x.get('perception', '?'):<7} ({x['from']})")
        elif a.cmd == "set":
            if len(a.args) != 2 or not a.state:
                raise BrainsError("set --state <state> <robot> <profile>")
            choice = a.args[1].removesuffix(":hard")
            set_choice(a.state, a.args[0], choice, cfg)
            print(f"brains: {a.args[0]} plays {choice} from its next start")
        else:
            if len(a.args) != 1 or a.args[0] not in ROBOTS:
                raise BrainsError(f"profile-of <{'|'.join(ROBOTS)}>")
            print(effective(cfg, a.state, match=a.mode)[a.args[0]][0])
    except BrainsError as e:
        print(f"brains: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
