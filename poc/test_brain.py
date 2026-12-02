#!/usr/bin/env python3
"""poc/doom/brain.py (#121): the robots' decision over recorded frames of the house match (poc/doom/testdata/README.md) and, for an
enemy in sight (none was in the recordings), a synthetic frame that says so."""
import gzip
import random
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "doom"))
import brain  # noqa: E402

DATA = HERE / "doom" / "testdata"


def rec(name: str) -> bytes:
    return gzip.decompress((DATA / f"house-robot-a-{name}.rgb.gz").read_bytes())


def synthetic_enemy(base: bytes, x0: int, x1: int) -> bytes:
    """A recorded frame with a block of a player's green (Odamex's default marine colour) painted at columns x0..x1, rows 60..120:
    SYNTHETIC, the recordings have no player in sight."""
    f = bytearray(base)
    for y in range(60, 120):
        for x in range(x0, x1):
            i = (y * brain.W + x) * 3
            f[i:i + 3] = bytes((40, 200, 30))
    return bytes(f)


def reflex(seed=1) -> brain.Brain:
    return brain.Brain("reflex", rng=random.Random(seed))


class Features(unittest.TestCase):
    def test_recorded_frames_have_no_enemy_and_the_death_screen_is_red(self):
        for name in ("a3", "a4", "a6", "a8"):
            f = brain.features(rec(name), None)
            self.assertEqual(f["cols"], [], name)
            self.assertLess(f["red"], brain.HIT_RED, name)
        self.assertGreaterEqual(brain.features(rec("a9"), None)["red"], brain.DEAD_RED)

    def test_the_same_picture_does_not_move_and_another_does(self):
        self.assertEqual(brain.features(rec("a6"), rec("a6"))["diff"], 0)
        self.assertGreater(brain.features(rec("a4"), rec("a3"))["diff"], brain.WALL_DIFF)


class Reflex(unittest.TestCase):
    def test_an_empty_corridor_runs_forward(self):
        b = reflex()
        self.assertEqual(b.decide(rec("a3")), {brain.FWD})
        self.assertEqual(b.decide(rec("a4")), {brain.FWD}, "the picture moved: no wall")

    def test_forward_into_a_wall_turns(self):
        b = reflex()
        self.assertEqual(b.decide(rec("a6")), {brain.FWD})
        keys = b.decide(rec("a6"))                    # pressed forward, the picture did not change
        self.assertIn(keys - {brain.FIRE}, ({brain.LEFT}, {brain.RIGHT}))
        self.assertEqual(b.count["walls"], 1)
        self.assertEqual(b.decide(rec("a6")), keys, "the turn lasts a few ticks")

    def test_an_enemy_aside_is_turned_to_and_fired_at_and_centred_is_fired_at(self):   # synthetic frames (see synthetic_enemy)
        self.assertEqual(reflex().decide(synthetic_enemy(rec("a3"), 20, 60)), {brain.LEFT, brain.FIRE})
        self.assertEqual(reflex().decide(synthetic_enemy(rec("a3"), 260, 300)), {brain.RIGHT, brain.FIRE})
        b = reflex()
        self.assertEqual(b.decide(synthetic_enemy(rec("a3"), 150, 170)), {brain.FIRE})
        self.assertEqual(b.count["aims"], 1)

    def test_a_hit_strafes_firing(self):
        b = reflex()
        b.decide(rec("a8"))
        red = bytearray(rec("a8"))                     # the damage flash: the view turns redder, short of the death screen
        for i in range(0, len(red), 3):
            red[i] = min(255, red[i] + 40)
        keys = b.decide(bytes(red))
        self.assertIn(brain.STRAFE, keys)
        self.assertIn(brain.FIRE, keys)
        self.assertEqual(b.count["hits"], 1)

    def test_dead_it_presses_use_again_and_again_to_respawn(self):   # Use: the only key that respawns (server.sh, DESIGN.md)
        b = reflex()
        b.decide(rec("a8"))
        presses = [b.decide(rec("a9")) for _ in range(4)]
        self.assertEqual(presses, [{brain.USE}, set(), {brain.USE}, set()])

    def test_no_frames_falls_back_to_the_pattern(self):
        b = reflex()
        self.assertIn(brain.FIRE, b.decide(None))


class Pattern(unittest.TestCase):
    def test_the_old_patterns_and_fire_let_go_once_a_cycle(self):
        b = brain.Brain("pattern", "a", fps=5)       # a: right for 2.5 s, forward 0.8 s
        turn, fwd = b.cycle
        keys = [b.decide(None) for _ in range(turn + fwd)]
        self.assertEqual(keys[:turn], [{brain.FIRE, brain.RIGHT}] * turn)
        self.assertEqual(keys[turn:-1], [{brain.FIRE, brain.FWD}] * (fwd - 1))
        self.assertEqual(keys[-1], {brain.FWD}, "fire let go once a cycle, as the old loop did")
        self.assertEqual((turn, fwd), (12, 4))

    def test_random_changes_its_keys_every_three_ticks_and_a_bad_profile_is_refused(self):
        b = brain.Brain("random", rng=random.Random(3))
        keys = [b.decide(None) for _ in range(9)]
        self.assertEqual(keys[0], keys[1])
        self.assertEqual(keys[1], keys[2])
        with self.assertRaises(ValueError):
            brain.Brain("smart")


class Press(unittest.TestCase):
    def test_only_the_changes_are_sent(self):
        calls = []
        real = brain.subprocess.run
        brain.subprocess.run = lambda argv, **kw: calls.append(argv)
        try:
            brain.press({brain.FWD, brain.FIRE}, {brain.FIRE, brain.LEFT}, ":99")
            brain.press({brain.FIRE}, {brain.FIRE}, ":99")
        finally:
            brain.subprocess.run = real
        self.assertEqual(calls, [["xdotool", "keyup", "Up", "keydown", "Left"]])


class Driven(unittest.TestCase):
    """#122: the keys a visitor holds, written by the host's streamer to /tmp/drive, replace the brain's while fresh."""

    def setUp(self):
        import tempfile
        self.f = Path(tempfile.mkdtemp()) / "drive"

    def write(self, hold):
        self.f.write_text(__import__("json").dumps({"hold": hold}))

    def test_fresh_keys_map_to_the_games_keys_and_nothing_else(self):
        self.write(["up", "fire", "strafe-left", "Return", "say hi", 7])
        self.assertEqual(brain.driven(str(self.f)), {"Up", "ctrl", "alt", "Left"})

    def test_stale_absent_or_garbage_is_the_brain_again(self):
        self.assertIsNone(brain.driven(str(self.f)))
        self.write(["up"])
        import os
        st = os.stat(self.f)
        self.assertIsNone(brain.driven(str(self.f), now=st.st_mtime + 2), "older than 1.5 s: let go")
        self.f.write_text("not json")
        self.assertIsNone(brain.driven(str(self.f)))
        self.f.write_text('{"hold": "up"}')
        self.assertIsNone(brain.driven(str(self.f)))
        self.write([])
        self.assertEqual(brain.driven(str(self.f)), set(), "driven with no key held: nothing pressed, not the brain")

if __name__ == "__main__":
    unittest.main()
