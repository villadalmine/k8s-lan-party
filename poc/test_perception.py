#!/usr/bin/env python3
"""#130: perception reads the status bar of real recorded frames exactly, and of synthetic ones drawn with the same font; events from two
reads in a row; a broken font is refused; the cost of a read. The font is FreeDM's own (doom/testdata/stfont.json, extracted from
freedm.wad with `perception.py font`); when PERCEPTION_WAD names a freedm.wad, the font read from it must be the same."""
import json
import os
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "doom"))
import brain  # noqa: E402
import perception as pc  # noqa: E402

DATA = HERE / "doom" / "testdata"
FONT = pc.Font.from_json(str(DATA / "stfont.json"))


def frame(name: str) -> bytes:
    return pc.load(str(DATA / f"house-robot-a-{name}.rgb.gz"))


def draw(base: bytes, glyph: str, x: int, y: int) -> bytes:
    """A glyph drawn into a frame as Doom draws a patch (its offsets apply)."""
    f = bytearray(base)
    w, h, lo, to, px = FONT.glyphs[glyph]
    for gx, gy, r, g, b in px:
        i = ((y - to + gy) * pc.W + x - lo + gx) * 3
        f[i:i + 3] = bytes((r, g, b))
    return bytes(f)


def number(base: bytes, value: int, right: int) -> bytes:
    """A big number as Doom's STlib_drawNum draws it: right-aligned digits, a minus 8 to the left of the leftmost one."""
    f = blank(base, right)
    digits = str(abs(value))
    x = right
    for d in reversed(digits):
        x -= pc.BIG
        f = draw(f, f"STTNUM{d}", x, pc.BIG_Y)
    if value < 0:
        f = draw(f, "STTMINUS", x - 8, pc.BIG_Y)
    return f


def blank(base: bytes, right: int) -> bytes:
    """The status bar's dark field behind a number: the number there before is wiped (as Doom redraws the field)."""
    f = bytearray(base)
    for y in range(pc.BIG_Y, pc.BIG_Y + 16):
        for x in range(right - 3 * pc.BIG, right):   # three digits wide: never the field next to it
            f[(y * pc.W + x) * 3:(y * pc.W + x) * 3 + 3] = b"\x20\x20\x20"
    return bytes(f)


class RealFrames(unittest.TestCase):
    """Recorded frames of the week demo (doom/testdata/README.md), their values read by eye from the pictures."""

    def test_the_status_bar_is_read_exactly(self):
        for name, want in [("a3", dict(ammo=40, health=100, frags=0, armour=0)), ("a4", dict(ammo=40, health=100, frags=0, armour=0)),
                           ("a6", dict(ammo=40, health=55, frags=1, armour=0)), ("a8", dict(ammo=40, health=55, frags=1, armour=0))]:
            p = pc.perceive(frame(name), FONT)
            self.assertEqual({k: p[k] for k in want}, want, name)
            self.assertEqual((p["bullets"], p["bullets_max"], p["shells"], p["shells_max"], p["rockets"], p["rockets_max"], p["cells"],
                              p["cells_max"]), (50, 200, 40, 50, 0, 50, 0, 300), name)
            self.assertEqual(p["weapon"], "shotgun", name + ": the ammo in hand is the shells'")
            self.assertTrue(p["statusbar"])
            self.assertFalse(p["dead"])

    def test_the_death_screen_is_read_through_its_red_and_is_dead(self):
        """The death screen tints everything red, the status bar too: it is still read (ammo 5, health 0 %, frags 0, armour 0 %)."""
        p = pc.perceive(frame("a9"), FONT)
        self.assertEqual((p["ammo"], p["health"], p["frags"], p["armour"]), (5, 0, 0, 0))
        self.assertEqual((p["bullets"], p["shells"], p["rockets"], p["cells"]), (50, 40, 5, 0))
        self.assertTrue(p["dead"])

    def test_a_pickup_flash_and_a_negative_frag_count_on_real_frames(self):
        """Recorded on the week demo 2026-12-15: the gold flash of "You got the rocket launcher!" tints the whole screen (an exact
        colour match failed: a false death); a real -4 on the frags."""
        p = pc.perceive(pc.load(str(DATA / "house-robot-a-pickup-flash.rgb.gz")), FONT)
        self.assertEqual((p["ammo"], p["health"], p["frags"], p["armour"]), (20, 100, -3, 0))
        self.assertEqual((p["bullets"], p["shells"], p["rockets"], p["cells"]), (50, 20, 5, 0))   # the launcher brings 5 rockets
        self.assertFalse(p["dead"])
        p = pc.perceive(pc.load(str(DATA / "house-robot-a-frags-minus-4.rgb.gz")), FONT)
        self.assertEqual((p["ammo"], p["health"], p["frags"], p["armour"]), (50, 100, -4, 0))

    def test_a_frame_without_a_status_bar_reads_nothing(self):
        p = pc.perceive(bytes(pc.FRAME), FONT)
        self.assertFalse(p["statusbar"])
        self.assertIsNone(p["health"])

    def test_a_read_costs_little(self):
        f = frame("a3")
        t0 = time.process_time()
        for _ in range(10):
            pc.perceive(f, FONT)
        ms = (time.process_time() - t0) * 100
        self.assertLess(ms, 100, f"{ms:.0f} ms a read: the brain reads once a second, so under 10 % of a core")


class SyntheticFrames(unittest.TestCase):
    """Numbers no recorded frame shows, drawn with the same font where Doom draws them (said so: not a real game's frame)."""

    def test_health_37_and_0_and_a_negative_frag_count(self):
        base = frame("a3")
        f = number(number(base, 37, pc.FIELDS["health"]), -5, pc.FIELDS["frags"])
        p = pc.perceive(f, FONT)
        self.assertEqual((p["health"], p["frags"]), (37, -5))
        p = pc.perceive(number(base, 0, pc.FIELDS["health"]), FONT)
        self.assertEqual(p["health"], 0)
        self.assertTrue(p["dead"])
        self.assertEqual(pc.perceive(number(base, 125, pc.FIELDS["ammo"]), FONT)["ammo"], 125)

    def test_a_short_frame_is_refused(self):
        with self.assertRaises(ValueError):
            pc.perceive(b"\0" * 100, FONT)


class Events(unittest.TestCase):
    def p(self, **kw):
        base = dict(ammo=40, health=100, armour=0, frags=0, bullets=50, shells=40, rockets=0, cells=0, dead=False, statusbar=True)
        base.update(kw)
        return base

    def test_each_event(self):
        self.assertEqual(pc.events(None, self.p()), [])
        self.assertEqual(pc.events(self.p(), self.p(health=60)), ["hit"])
        self.assertEqual(pc.events(self.p(), self.p(frags=1)), ["frag"])
        self.assertEqual(pc.events(self.p(frags=2), self.p(frags=1)), ["self-kill"])
        self.assertEqual(pc.events(self.p(), self.p(rockets=2)), ["pickup"])
        self.assertEqual(pc.events(self.p(), self.p(health=0, dead=True)), ["died"])
        self.assertEqual(pc.events(self.p(dead=True, statusbar=False), self.p()), ["respawned"])

    def test_the_brain_counts_a_death_once_and_a_suicide_across_it(self):
        with tempfile.TemporaryDirectory() as d:
            seen = brain.Seen("/nonexistent.wad", os.path.join(d, "p.json"), 1)
            seen.font = FONT
            alive, dead = frame("a6"), frame("a9")
            for f in (alive, dead, dead, dead):
                seen.frame(f)
            self.assertEqual(seen.count["deaths"], 1, "the scoreboard stays a few seconds: one death")
            seen.frame(number(alive, 0, pc.FIELDS["frags"]))   # respawned with one frag fewer: the rocket at the wall
            self.assertEqual(seen.count["self-kills"], 1)
            on_disk = json.loads(Path(d, "p.json").read_text())
            self.assertEqual(on_disk["frags"], 0)
            self.assertIn("respawned", on_disk["events"])
            self.assertIn("1 self-kills", seen.summary())

    def test_a_count_read_under_the_red_of_a_death_is_no_kill(self):
        """#214, recorded 2026-12-24: the counter says 10 and the red screen makes it read as 40."""
        red = pc.load(str(DATA / "agent-death-frags-10.rgb.gz"))
        self.assertGreaterEqual(pc.perceive(red, FONT)["red"], brain.DEAD_RED)
        seen = brain.Seen("/nonexistent.wad", "/nonexistent/p.json", 1)
        seen.font = FONT
        ten = number(frame("a6"), 10, pc.FIELDS["frags"])
        got = [seen.frame(f) for f in (ten, red, red, ten)]
        self.assertEqual([p["frags"] for p in got], [10, 10, 10, 10])
        self.assertEqual([(seen.count[k]) for k in ("frags", "self-kills", "deaths")], [0, 0, 1])
        seen.frame(red)
        self.assertEqual(seen.frame(number(ten, 11, pc.FIELDS["frags"]))["events"].count("frag"), 1, "a rocket that killed after its owner died is told in the next life")

    def test_no_font_no_perception_and_the_robot_plays_on(self):
        seen = brain.Seen("/nonexistent.wad", "/nonexistent/p.json", 1)
        self.assertIsNone(seen.frame(frame("a3")))
        self.assertEqual(seen.summary(), "no perception")


class Fonts(unittest.TestCase):
    def test_a_broken_wad_or_font_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            for name, data in [("empty.wad", b""), ("junk.wad", b"NOTAWAD!" * 4), ("nolumps.wad", b"IWAD" + struct.pack("<ii", 0, 12))]:
                Path(d, name).write_bytes(data)
                with self.assertRaises(pc.FontError, msg=name):
                    pc.Font.from_wad(str(Path(d, name)))
            Path(d, "f.json").write_text('{"glyphs": {}}')
            with self.assertRaises(pc.FontError):
                pc.Font.from_json(str(Path(d, "f.json")))

    @unittest.skipUnless(os.environ.get("PERCEPTION_WAD"), "PERCEPTION_WAD names no freedm.wad")
    def test_the_recorded_font_is_the_wads(self):
        self.assertEqual(pc.Font.from_wad(os.environ["PERCEPTION_WAD"]).to_json(), json.loads((DATA / "stfont.json").read_text()))


if __name__ == "__main__":
    unittest.main()
