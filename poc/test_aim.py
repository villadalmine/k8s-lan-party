#!/usr/bin/env python3
"""How a robot sees and aims (#188): the foe in magenta and not the medikits, never a body on the floor, the screen as it is now, and turns as
long as the angle needs. The frames are recorded from real matches (poc/doom/testdata)."""
import json
import math
import random
import re
import struct
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "doom"))
sys.path.insert(0, str(HERE))
import brain  # noqa: E402
from test_brain import rec  # noqa: E402
from test_tactics import seen  # noqa: E402
from test_team import GREEN, MAGENTA, paint  # noqa: E402


def cols(frame, team=False):
    return brain.features(frame, None, team)["cols"]


def xwd(rgb: bytes, width=brain.W, height=brain.H, order=0) -> bytes:
    head = [100 + 8, 7, 2, 24, width, height, 0, order, 32, 0, 32, 32, width * 4, 4, 0xff0000, 0xff00, 0xff, 8, 256, 256, width, height, 0, 0, 0]
    pixels = bytearray(width * height * 4)
    pixels[2::4], pixels[1::4], pixels[0::4] = rgb[0::3], rgb[1::3], rgb[2::3]
    return struct.pack(">25I", *head) + b"Xvfb :9\0" + bytes(12 * 256) + bytes(pixels)


class Sight(unittest.TestCase):
    def test_a_real_foe_is_seen_and_a_real_body_is_not(self):
        self.assertGreaterEqual(len(cols(rec("foe-far"))), brain.TARGET_MIN)
        self.assertEqual(cols(rec("foe-body")), [], "a robot fired at this one for half a minute")

    def test_with_no_teams_green_is_a_medikit_and_no_corridor_has_a_foe(self):
        self.assertEqual(cols(paint(rec("a3"), (GREEN, 140, 180))), [])
        for name in ("a3", "a4", "a6", "a8", "a9"):
            self.assertEqual(cols(rec(name)), [], name)
        f = brain.features(paint(rec("a3"), (MAGENTA, 140, 180)), None, False)
        self.assertEqual((f["friends"], len(f["cols"]) > 20), ([], True), "magenta is the foe, nobody is a friend")
        self.assertLess(f["red"], brain.HIT_RED)

    def test_two_foes_are_two_and_the_nearer_one_is_the_target(self):
        got = cols(paint(rec("a3"), (MAGENTA, 40, 60), (MAGENTA, 200, 260)))
        self.assertTrue(got and min(got) >= 200, "never the empty middle between them")

    def test_a_foe_far_below_is_still_one_on_its_feet(self):
        self.assertEqual(brain.standing([(100, y) for y in range(100, 130, 4)]), [100] * 8)
        self.assertEqual(brain.standing([(x, 120) for x in range(100, 140, 4)]), [])
        self.assertEqual(brain.standing([]), [])


class Aim(unittest.TestCase):
    def test_a_turn_is_as_long_as_the_measures_say(self):
        px = lambda deg: brain.W / 2 * math.tan(math.radians(deg))  # noqa: E731
        for deg, ms in ((3.5, 47), (8.8, 137), (15.8, 177), (26, 217)):   # Odamex 12.3.0 with idmypos, 2026-12-22
            self.assertAlmostEqual(1000 * brain.tap(px(deg)), ms, delta=12, msg=deg)
            self.assertEqual(brain.tap(px(deg)), brain.tap(-px(deg)))
        self.assertTrue(all(brain.tap(a) < brain.tap(a + 1) for a in range(0, 159)))

    def fighter(self):
        b = brain.Brain("tactical", rng=random.Random(1), team=False)
        b.decide(rec("a3"), seen(weapon="shotgun"))
        return b

    def test_near_the_middle_it_taps_and_far_it_holds(self):
        b = self.fighter()
        keys = b.decide(paint(rec("a4"), (MAGENTA, 176, 200)), seen(weapon="shotgun"))
        self.assertLessEqual({brain.RIGHT, brain.FIRE}, keys)
        self.assertEqual(b.tap[0], brain.RIGHT)
        self.assertLess(b.tap[1], brain.TAP_MAX)
        b = self.fighter()
        self.assertIn(brain.LEFT, b.decide(paint(rec("a4"), (MAGENTA, 0, 24)), seen(weapon="shotgun")))
        self.assertIsNone(b.tap)
        b = self.fighter()
        self.assertFalse({brain.LEFT, brain.RIGHT} & b.decide(paint(rec("a4"), (MAGENTA, 148, 176)), seen(weapon="shotgun")))

    def test_a_foe_far_away_is_a_pixel_and_is_seen(self):
        f = bytearray(rec("a3"))
        self.assertEqual(brain.features(bytes(f), None, False)["cols"], [])
        k = (81 * brain.W + 201) * 3   # between the samples of one in 4 x 4
        f[k:k + 3] = bytes((159, 0, 155))
        self.assertEqual(brain.features(bytes(f), None, False)["cols"], [201] * brain.TARGET_MIN)
        self.assertEqual(brain.features(bytes(f), None, True)["cols"], [], "in a team match magenta is a teammate")
        low = bytearray(rec("a3"))
        j = (93 * brain.W + 201) * 3   # a body on the floor far away: a pixel too, under the horizon
        low[j:j + 3] = bytes((159, 0, 155))
        self.assertEqual(brain.features(bytes(low), None, False)["cols"], [])
        self.assertEqual(len(brain.features(bytes(low), None, False, lambda x, y: True)["cols"]), brain.TARGET_MIN, "the map has a lower floor that way")
        k += 1   # the same three bytes across two pixels are not that colour
        g = bytearray(rec("a3"))
        g[k:k + 3] = bytes((159, 0, 155))
        self.assertEqual(brain.far_foe(bytes(g)), [])

    def test_a_short_turn_is_let_go_of(self):
        said, slept = [], []
        run, sleep = brain.press, brain.time.sleep
        brain.press, brain.time.sleep = (lambda old, new, d: said.append((sorted(old), sorted(new)))), slept.append
        try:
            self.assertEqual(brain.act(set(), {"Left", "ctrl"}, ("Left", 0.1), ":1"), {"ctrl"})
            self.assertEqual(said, [([], ["Left", "ctrl"]), (["Left", "ctrl"], ["ctrl"])])
            self.assertAlmostEqual(slept[0], 0.084)
            said.clear()
            brain.act({"Left"}, {"Left"}, ("Left", 0.1), ":1")
            self.assertEqual(said[0], (["Left"], []), "held from a long turn: up first, a tap starts slow")
            self.assertEqual(brain.act(set(), {"Left"}, None, ":1"), {"Left"})
        finally:
            brain.press, brain.time.sleep = run, sleep


class ScreenFile(unittest.TestCase):
    def test_it_reads_the_picture_as_it_is_now(self):
        p = Path(tempfile.mkdtemp()) / "Xvfb_screen0"
        p.write_bytes(xwd(rec("a3")))
        s = brain.Screen(str(p))
        self.assertEqual(s.frame(), rec("a3"))
        p.write_bytes(xwd(rec("a4")))
        self.assertEqual(s.frame(), rec("a4"))
        p.write_bytes(xwd(rec("a4"))[:-1])
        self.assertRaises(OSError, s.frame)

    def test_another_screen_is_refused(self):
        p = Path(tempfile.mkdtemp()) / "x"
        for data in (xwd(bytes(640 * 400 * 3), 640, 400), xwd(rec("a3"), order=1)):
            p.write_bytes(data)
            self.assertRaises(ValueError, brain.Screen, str(p))
        p.write_bytes(b"short")
        self.assertRaises(struct.error, brain.Screen, str(p))

    def test_client_sh_keeps_the_picture_where_the_brain_is_told_to_look(self):
        sh = (HERE / "doom/client.sh").read_text()
        self.assertIn('-fbdir "$OUT/fb"', sh)
        self.assertIn('--screen-file "$OUT/fb/Xvfb_screen0"', sh)
        self.assertRegex(sh, r'(?m)^TEAMARGS=\(\+r_forceenemycolor 1 \+r_enemycolor "ff 00 ff"\)$')
        self.assertTrue(re.search(r'blue\|red\) TEAMARGS=\(.*r_teamcolor "ff 00 ff".*r_enemycolor "40 cf 00"', sh), "with teams magenta is a teammate")

    def test_a_session_on_the_screen_file(self):
        d = Path(tempfile.mkdtemp())
        (d / "fb").write_bytes(xwd(paint(rec("a3"), (MAGENTA, 176, 200))))
        said, run = [], brain.press
        brain.press = lambda old, new, disp: said.append(sorted(new))
        try:
            self.assertEqual(brain.main(["--profile", "tactical", "--seconds", "0.9", "--screen-file", str(d / "fb"), "--wad", str(d / "none"),
                                         "--drive-file", str(d / "drive"), "--perception-file", str(d / "p"), "--where-file", str(d / "w"),
                                         "--game-log", str(d / "log"), "--trace", str(d / "t")]), 0)
        finally:
            brain.press = run
        self.assertTrue(any(brain.RIGHT in k and brain.FIRE in k for k in said), said)
        rows = [json.loads(x) for x in (d / "t").read_text().splitlines()]
        self.assertGreaterEqual(len(rows), 3)
        self.assertEqual((d / "t.rgb").stat().st_size, len(rows) * brain.FRAME)


if __name__ == "__main__":
    unittest.main()
