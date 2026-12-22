#!/usr/bin/env python3
"""poc/doom/bench.py (#187): the judge on a server's log, the spread, and a whole benchmark with a fake container engine."""
import math
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "doom"))
import bench  # noqa: E402

LOG = """[21:00:01] robot-a joined the game.
[21:00:40] robot-b chewed on robot-a's shotgun.
[21:00:50] robot-b should have stood back.
<CHAT> robot-b: robot-a disconnected. (99 FRAGS, 0 DEATHS)
[21:01:00] robot-a disconnected. (1 FRAGS, 0 DEATHS)
[21:01:00] robot-b2 disconnected. (-1 FRAGS, 2 DEATHS)
"""
SAID = "client robot-a: brain tactical: 290 frames (3 dropped), 9 walls, 12 aims, 1 hits, 0 ticks driven; 7 sectors, 81 ms of CPU a second\n"


def side(score, frames=1.0):
    return {"score": score, "deaths": 0, "kills": score, "own_rockets": 0, "aims": 1, "sectors": 1, "cpu_ms": 50, "frames": frames}


class Bench(unittest.TestCase):
    def test_the_judge_reads_the_servers_numbers_not_the_chat(self):
        a = bench.judge(LOG, "robot-a", SAID, 60)
        self.assertEqual(a, {"score": 1, "deaths": 0, "kills": 1, "own_rockets": 0, "aims": 12, "sectors": 7, "cpu_ms": 81, "frames": 0.97})
        b = bench.judge(LOG, "robot-b", SAID, 60)
        self.assertEqual((b["score"], b["deaths"], b["own_rockets"]), (-1, 2, 1), "the server's number after a name is the same robot")
        self.assertIsNone(bench.judge(LOG.split("[21:01:00]")[0], "robot-a", SAID, 60), "it never left: no score")
        self.assertIsNone(bench.judge(LOG, "robot-a", "client robot-a: no server answered", 60))

    def test_the_spread(self):
        mean, half = bench.spread([1, 2, 3, 4])
        self.assertAlmostEqual(mean, 2.5)
        self.assertAlmostEqual(half, 3.18 * math.sqrt(5 / 3) / 2, places=3)
        self.assertEqual(bench.spread([5]), (5, math.inf))

    def test_a_winner_only_when_the_difference_is_more_than_luck_and_starved_matches_do_not_count(self):
        def m(n, first, second, frames=1.0, names=("tactical", "reflex"), other=1.0):
            a, b = (side(first, frames), side(second, other)) if n % 2 == 0 else (side(second, other), side(first, frames))
            return {"match": n, "sides": dict(zip(("robot-a", "robot-b"), names if n % 2 == 0 else names[::-1])), "robot-a": a, "robot-b": b}
        sure = [m(n, 5 + n % 2, 1) for n in range(8)]
        lines, d = bench.table("tactical", "reflex", sure + [m(8, 0, 90, frames=0.5), {"match": 9, "sides": {}, "error": "boom"}])
        self.assertEqual((d["counted"], d["diff"], d["verdict"]), (8, 4.5, "tactical plays better"))
        self.assertIn("match 8: starved", "\n".join(lines))
        self.assertIn("match 9: boom", "\n".join(lines))
        _, d = bench.table("tactical", "reflex", [m(n, 5 if n % 4 < 2 else -5, 0) for n in range(8)])
        self.assertIn("no difference shown", d["verdict"])
        _, d = bench.table("tactical", "reflex", [m(0, 9, 0)])
        self.assertEqual((d["half"], "no difference shown" in d["verdict"]), (None, True), "one match proves nothing")
        blind = [m(n, 3 + n % 2, 0, names=("reflex", "pattern"), other=0.0) for n in range(8)]
        lines, d = bench.table("reflex", "pattern", blind + [m(8, 0, 0, 0.5, ("reflex", "pattern"), 0.0)])
        self.assertEqual((d["counted"], d["verdict"]), (8, "reflex plays better"), "pattern reads no screen: no frames is not starved")
        self.assertIn("match 8: starved", "\n".join(lines))

    def test_a_match_swaps_the_sides_and_always_removes_its_containers(self):
        calls = []
        def run(argv, **kw):
            calls.append(argv[1:])
            out = LOG if argv[1] == "logs" and not argv[2].endswith(("-a", "-b")) else SAID
            return subprocess.CompletedProcess(argv, 1 if argv[1] == "wait" and broken else 0, out if argv[1] == "logs" else "", "gone")
        sleep, bench.time.sleep = bench.time.sleep, lambda s: None
        try:
            broken = False
            m = bench.Match("podman", "img", 60, run=run).play(1, "tactical", "reflex")
            self.assertEqual(m["sides"], {"robot-a": "reflex", "robot-b": "tactical"})
            self.assertEqual(m["robot-a"]["score"], 1)
            broken = True
            calls.clear()
            self.assertIn("gone", bench.Match("podman", "img", 60, run=run).play(0, "tactical", "reflex")["error"])
            self.assertEqual(len([c for c in calls if c[0] == "rm"]), 3)
        finally:
            bench.time.sleep = sleep

    def test_it_mounts_every_script_the_image_has(self):
        """A script left out would be the image's old one: what is measured would not be this checkout."""
        copied = next(x for x in (Path(bench.HERE) / "Containerfile").read_text().splitlines() if x.startswith("COPY server.sh"))
        self.assertEqual(set(copied.split()[1:-1]) - {"watch-client.sh", "play-client.sh", "watch_stream.py"}, set(bench.SCRIPTS))


if __name__ == "__main__":
    unittest.main()
