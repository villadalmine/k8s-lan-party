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

    def test_186_a_session_does_not_end_under_its_driver(self):
        import os
        f = str(self.f)
        self.assertFalse(brain.over(-1, f), "its time is not up")
        self.assertTrue(brain.over(0, f), "nobody ever drove")
        self.write([])
        t = os.stat(f).st_mtime
        self.assertFalse(brain.over(5, f, now=t + 30), "between two keys nothing is written: still the driver's")
        self.assertTrue(brain.over(5, f, now=t + 61), "no key for a minute: the page ended the drive too")
        self.assertTrue(brain.over(brain.DRIVE_MORE, f, now=t), "never for ever")

    def test_186_a_server_gone_ends_the_session_on_time_driven_or_not(self):
        self.write(["up"])
        self.assertTrue(brain.over(0, str(self.f), alive=False), "a new session joins the server that came back")
        self.assertFalse(brain.over(-1, str(self.f), alive=False), "its time is not up: as before")
        snmp = self.f.with_name("snmp")
        def got(n):
            snmp.write_text(f"Ip: Forwarding\nIp: 1\nUdp: InDatagrams NoPorts\nUdp: {n} 4\n")
        link = brain.Link(str(snmp))
        got(100)
        self.assertTrue(link.alive(0))
        got(450)
        self.assertTrue(link.alive(10))
        self.assertTrue(link.alive(20), "a short silence")
        self.assertFalse(link.alive(21), "10 s of silence: the server is gone")
        got(451)
        self.assertTrue(link.alive(22))
        self.assertTrue(brain.Link(str(snmp) + ".none").alive(0), "it cannot tell: as if it were there")

    def test_186_the_limits_are_the_pages(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent / "page"))
        import drive
        self.assertEqual(brain.DRIVE_KEEP, drive.DRIVE_DEFAULTS["drive_idle_seconds"])
        self.assertEqual(brain.DRIVE_MORE, drive.DRIVE_DEFAULTS["drive_max_seconds"] + drive.DRIVE_DEFAULTS["drive_idle_seconds"])

    def test_186_the_loop_goes_on_while_driven_and_ends_after(self):
        import threading
        import time
        keep, brain.DRIVE_KEEP = brain.DRIVE_KEEP, 0.4
        real, brain.subprocess.run = brain.subprocess.run, lambda *a, **k: None
        stop = time.monotonic() + 1.2
        def drives():
            while time.monotonic() < stop:
                self.write(["left"])
                time.sleep(0.1)
        try:
            self.write(["left"])
            t = threading.Thread(target=drives)
            t.start()
            t0 = time.monotonic()
            brain.main(["--profile", "pattern", "--seconds", "0.2", "--fps", "20", "--drive-file", str(self.f)])
            took = time.monotonic() - t0
            t.join()
        finally:
            brain.DRIVE_KEEP, brain.subprocess.run = keep, real
        self.assertGreater(took, 1.2, "driven past its 0.2 s")
        self.assertLess(took, 4, "and it ended once nobody drove")

if __name__ == "__main__":
    unittest.main()
