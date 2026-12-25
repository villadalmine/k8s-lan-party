#!/usr/bin/env python3
"""The brains benchmark on CPU (#187): one robot brain against another, many short matches, and whether the difference is more than luck.

  poc/doom/bench.py tactical reflex                       # 12 matches of 180 s, as many at once as the cores allow
  poc/doom/bench.py tactical reflex --matches 20 --seconds 300 --json runs.json
  poc/doom/bench.py tactical tactical --against ../old/poc/doom   # this version of a brain against an older checkout's
  LLM_URL=http://<address>/v1 LLM_KEY=... poc/doom/bench.py strategist tactical   # a server of language models the containers can reach

Needs podman or docker and the Doom image (poc/doom/build.sh); no cluster. Each match is a server and two robots in containers that share one
network, with THIS checkout's scripts mounted over the image's, so a change is measured before an image is built. The numbers are the
server's own (the score it prints when a robot leaves, its obituaries), never the robots'. The sides take turns at who joins first. A
match in which a robot got under 90 % of its frames is starved: it is listed and not counted, so a busy computer cannot decide a winner.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import brains  # noqa: E402

FPS = 5
SCRIPTS = ("client.sh", "server.sh", "brain.py", "perception.py", "wadmap.py", "routes.py", "seat.py", "plan.py", "joined.py", "detector/detector.py", "detector/detector.onnx", "detector/detector.json")
LOOKS = ("reflex", "tactical", "team", "detector", "strategist")   # the brains that read the screen: the others count no frames, and cannot starve for them
LEFT = re.compile(r"^(?:\[[0-9:]+\] )?(robot-[ab])\d* disconnected\. \((-?\d+) FRAGS, (\d+) DEATHS\)$", re.M)
# the two-sided 95 % values of Student's t for n - 1 degrees of freedom; past the table, the normal's
T95 = (12.71, 4.30, 3.18, 2.78, 2.57, 2.45, 2.36, 2.31, 2.26, 2.23, 2.20, 2.18, 2.16, 2.14, 2.13, 2.12, 2.11, 2.10, 2.09, 2.09,
       2.08, 2.07, 2.07, 2.06, 2.06, 2.06, 2.05, 2.05, 2.05, 2.04)


def spread(xs: list[float]) -> tuple[float, float]:
    """The mean, and the half width of its 95 % interval (infinite with fewer than two values)."""
    if len(xs) < 2:
        return (xs[0] if xs else 0.0), math.inf
    t = T95[len(xs) - 2] if len(xs) - 2 < len(T95) else 1.96
    return statistics.fmean(xs), t * statistics.stdev(xs) / math.sqrt(len(xs))


def judge(log: str, robot: str, said: str, seconds: float) -> dict | None:
    """One robot's match: the server's score and deaths, its kills and own rockets, and what its brain said of itself. None: it did not play."""
    left = [m for m in LEFT.finditer(log) if m.group(1) == robot]
    frames = re.search(r"brain [a-z]+: (\d+) frames", said)
    if not left or not frames:
        return None
    num = lambda what: next((int(x) for x in re.findall(rf"(\d+) {what}", said)), 0)  # noqa: E731
    return {"score": int(left[-1].group(2)), "deaths": int(left[-1].group(3)), "kills": brains.score(log, robot)[0],
            "own_rockets": brains.stood_back(log, robot), "aims": num("aims"), "sectors": num("sectors"), "cpu_ms": num("ms of CPU"),
            "frames": round(int(frames.group(1)) / (seconds * FPS), 2), **({"plans": p.group(1)} if (p := re.search(r"plans: (.*)", said)) else {})}


class Match:
    def __init__(self, engine: str, image: str, seconds: int, run=subprocess.run, against: Path | None = None):
        self.engine, self.image, self.seconds, self.run = engine, image, seconds, run
        self.against = against or HERE   # where the second brain's scripts are: another checkout's poc/doom

    def do(self, *args: str, timeout: float = 60) -> str:
        r = self.run([self.engine, *args], capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            raise RuntimeError(f"{self.engine} {args[0]}: {(r.stderr or '').strip()[-300:]}")
        return (r.stdout or "") + (r.stderr or "")

    def start(self, name: str, net: list[str], env: dict, *cmd: str, scripts: Path = HERE) -> None:
        mounts = [x for s in SCRIPTS if (scripts / s).is_file()   # an older checkout has fewer
                  for x in ("-v", f"{scripts / s}:/usr/local/bin/{Path(s).name}:ro")]
        self.do("run", "-d", "--name", name, *net, "--security-opt", "label=disable", *mounts,
                *(x for k, v in env.items() for x in ("-e", f"{k}={v}")), self.image, *cmd)

    def play(self, n: int, first: str, second: str) -> dict:
        """Match n: `first` is robot-a in even matches and robot-b in odd ones, so neither profile always joins first."""
        sides = {"robot-a": first, "robot-b": second} if n % 2 == 0 else {"robot-a": second, "robot-b": first}
        srv = f"doom-bench-{os.getpid()}-{n}"
        names = [srv]
        out: dict = {"match": n, "sides": sides}
        try:
            self.start(srv, [], {"GAME": "dm"}, "server.sh")
            time.sleep(2)
            for i, (robot, profile) in enumerate(sides.items()):
                names.append(f"{srv}-{robot}")
                self.start(names[-1], ["--network", f"container:{srv}"], {"BRAIN": profile.partition(":")[0], "SKILL": profile.partition(":")[2] or "hard", "PATTERN": robot[-1], "DISPLAY_NUM": 91 + i,
                                                                                        **({k: os.environ[k] for k in ("LLM_URL", "LLM_KEY") if k in os.environ} if profile.startswith("strategist") else {})},
                           "client.sh", "127.0.0.1", "10666", str(self.seconds), robot, scripts=HERE if (i == 0) == (n % 2 == 0) else self.against)
            for c in names[1:]:
                self.do("wait", c, timeout=self.seconds + 120)
            time.sleep(1)
            log = self.do("logs", srv)
            for c, (robot, profile) in zip(names[1:], sides.items()):
                out[robot] = judge(log, robot, self.do("logs", c), self.seconds)
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
            out["error"] = str(e)[-300:]
        finally:
            for c in reversed(names):
                self.run([self.engine, "rm", "-f", c], capture_output=True, text=True)
        return out


def table(first: str, second: str, matches: list[dict], versions: bool = False) -> tuple[list[str], dict]:
    """The lines to print and the numbers: only matches both robots played with enough frames count."""
    good, lost = [], []
    if versions:   # the same brain, maybe, from two checkouts
        first, second = f"{first} here", f"{second} there"
    for m in matches:
        a, b = m.get("robot-a"), m.get("robot-b")
        if a and b and all(m[r]["frames"] >= 0.9 for r, brain in m["sides"].items() if brain.partition(":")[0] in LOOKS):
            good.append((a, b) if m["match"] % 2 == 0 else (b, a))
        else:
            lost.append(f"match {m['match']}: " + (m.get("error") or ("a robot did not play to the end" if not (a and b) else
                        f"starved ({a['frames']:.0%} and {b['frames']:.0%} of the frames)")))
    lines = [f"{'':<15} {'SCORE':>13} {'KILLS':>6} {'DEATHS':>7} {'OWN ROCKETS':>12} {'AIMS':>6} {'SECTORS':>8} {'CPU ms/s':>9}"]
    for i, name in enumerate((first, second)):
        rows = [g[i] for g in good]
        mean = lambda k: statistics.fmean(r[k] for r in rows) if rows else 0.0  # noqa: E731
        s, half = spread([r["score"] for r in rows])
        lines.append(f"{name:<15} {f'{s:.1f} +- {half:.1f}':>13} {mean('kills'):>6.1f} {mean('deaths'):>7.1f} {mean('own_rockets'):>12.1f} "
                     f"{mean('aims'):>6.0f} {mean('sectors'):>8.1f} {mean('cpu_ms'):>9.0f}")
    diff, half = spread([a["score"] - b["score"] for a, b in good])
    verdict = "no difference shown: more matches, or they play alike" if not abs(diff) > half else f"{first if diff > 0 else second} plays better"
    lines.append(f"{first} minus {second}, per match: {diff:+.1f} +- {half:.1f} (95 %, {len(good)} matches): {verdict}")
    lines += [f"match {m['match']}, {m['sides'][r]}: plans: {m[r]['plans']}" for m in matches for r in ("robot-a", "robot-b") if (m.get(r) or {}).get("plans")]
    lines += [f"not counted: {x}" for x in lost]
    return lines, {"first": first, "second": second, "counted": len(good), "diff": round(diff, 2),
                   "half": None if math.isinf(half) else round(half, 2), "verdict": verdict, "matches": matches}


def main(argv: list[str] | None = None) -> int:
    profiles = sorted(brains.RUNS) + [f"tactical:{s}" for s in ("easy", "normal")]   # #190: a brain and its difficulty (hard when not said)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("first", choices=profiles)
    ap.add_argument("second", choices=profiles)
    ap.add_argument("--matches", type=int, default=12)
    ap.add_argument("--seconds", type=int, default=180)
    ap.add_argument("--parallel", type=int, default=max(1, (os.cpu_count() or 2) // 3), help="matches at once (default: a third of the cores)")
    ap.add_argument("--image", default="", help="default: what poc/doom/build.sh --name says")
    ap.add_argument("--against", type=Path, default=None, help="the second brain's scripts: another checkout's poc/doom (this version against that one)")
    ap.add_argument("--json", default="", help="also write every match here")
    a = ap.parse_args(argv)
    engine = shutil.which("podman") or shutil.which("docker")
    if not engine:
        print("bench: podman or docker is needed", file=sys.stderr)
        return 2
    image = a.image or subprocess.run([str(HERE / "build.sh"), "--name"], capture_output=True, text=True).stdout.strip()
    if subprocess.run([engine, "image", "inspect", image], capture_output=True).returncode != 0:
        print(f"bench: no image {image or '?'} here (poc/doom/build.sh makes it; --image names another)", file=sys.stderr)
        return 2
    if a.against and not all((a.against / s).is_file() for s in ("client.sh", "server.sh", "brain.py")):
        print(f"bench: {a.against} is not a checkout's poc/doom", file=sys.stderr)
        return 2
    m = Match(engine, image, a.seconds, against=a.against and a.against.resolve())
    print(f"bench: {a.first} against {a.second}, {a.matches} matches of {a.seconds} s, {a.parallel} at once, {image}", flush=True)
    with ThreadPoolExecutor(a.parallel) as pool:
        done = list(pool.map(lambda n: m.play(n, a.first, a.second), range(a.matches)))
    lines, data = table(a.first, a.second, done, a.against is not None)
    print("\n".join(lines))
    if a.json:
        Path(a.json).write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    return 0 if data["counted"] else 1


if __name__ == "__main__":
    sys.exit(main())
