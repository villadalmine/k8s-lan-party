#!/usr/bin/env python3
"""poc/doom/wadmap.py (#131): the map as a graph. A small WAD is built here, in Doom's classic format: room A (0..256) and room B
(256..512) joined by a door sector D (a door line, its ceiling down while closed), a ledge L above room A (a step of 64: not climbed, but
dropped from) and a wall line flagged impassable between A and B. The lab reads the real FreeDM MAP15 inside the image (poc-doom DM45)."""
from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "doom"))
import wadmap  # noqa: E402


def wad(lumps: list[tuple[str, bytes]]) -> bytes:
    body, entries, off = b"", [], 12
    for name, data in lumps:
        entries.append(struct.pack("<ii8s", off, len(data), name.encode().ljust(8, b"\0")))
        body += data
        off += len(data)
    return struct.pack("<4sii", b"PWAD", len(lumps), 12 + len(body)) + body + b"".join(entries)


def square(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def build() -> bytes:
    # vertices of four rectangles: A (sector 0), B (1), door D (2) between them, ledge L (3) north of A
    verts, lines, sides = [], [], []
    sectors = [(0, 128, 0), (0, 128, 0), (0, 0, 0), (64, 192, 0)]   # floor, ceiling, tag; the door's ceiling is down (closed)

    def v(p):
        if p not in verts:
            verts.append(p)
        return verts.index(p)

    def line(p, q, front, back=None, special=0, flags=0):
        sides.append(front)
        r = len(sides) - 1
        left = -1
        if back is not None:
            sides.append(back)
            left = len(sides) - 1
        lines.append((v(p), v(q), flags | (0 if back is not None else 1), special, 0, r, left))

    # room A 0..256 x 0..256; door 256..288; room B 288..544; ledge above A: 0..256 x 256..320
    for (p, q) in [((0, 0), (256, 0)), ((0, 0), (0, 256))]:
        line(p, q, 0)
    line((256, 0), (256, 100), 0)                         # A's east wall, south part
    line((256, 100), (256, 156), 0, 2, special=1)         # the door line A|D (special 1: a manual door)
    line((256, 156), (256, 256), 0, 1, flags=1)           # A|B touching, flagged impassable: never an edge
    line((288, 156), (288, 100), 1, 2, special=1)         # B|D: a manual door has the door on the line's back side, on each face
    for (p, q) in [((256, 100), (288, 100)), ((256, 156), (288, 156))]:
        line(p, q, 2)
    for (p, q) in [((288, 0), (544, 0)), ((544, 0), (544, 256)), ((288, 256), (544, 256)), ((288, 0), (288, 100)), ((288, 156), (288, 256))]:
        line(p, q, 1)
    line((0, 256), (256, 256), 0, 3)                      # A|L: L's floor is 64 up (no climb), A is 64 down (a drop)
    for (p, q) in [((0, 256), (0, 320)), ((0, 320), (256, 320)), ((256, 256), (256, 320))]:
        line(p, q, 3)
    things = [(128, 128, 0, 11, 7), (400, 128, 0, 11, 7), (400, 200, 0, 2003, 7), (64, 64, 0, 2012, 7), (128, 288, 0, 2018, 7)]
    return wad([("MAP01", b""),
                ("THINGS", b"".join(struct.pack("<hhhhh", *t) for t in things)),
                ("LINEDEFS", b"".join(struct.pack("<hhhhhhh", *ln) for ln in lines)),
                ("SIDEDEFS", b"".join(struct.pack("<hh8s8s8sh", 0, 0, b"-", b"-", b"-", s) for s in sides)),
                ("VERTEXES", b"".join(struct.pack("<hh", *p) for p in verts)),
                ("SECTORS", b"".join(struct.pack("<hh8s8shhh", f, c, b"F", b"C", 160, 0, t) for f, c, t in sectors))])


class MapGraph(unittest.TestCase):
    def setUp(self):
        self.m = wadmap.Map(build(), "MAP01")

    def test_things_are_named_and_found_in_their_sector(self):
        by = {it["name"]: it for it in self.m.items()}
        self.assertEqual(by["rocket launcher"]["kind"], "weapon")
        self.assertEqual(by["rocket launcher"]["sector"], 1)
        self.assertEqual(by["medikit"]["sector"], 0)
        self.assertEqual(by["green armour"]["sector"], 3)
        self.assertEqual(self.m.summary()["deathmatch_starts"], 2)

    def test_a_door_is_crossed_an_impassable_line_is_not_a_ledge_is_dropped_from_not_climbed(self):
        self.assertEqual([(d["sector"], len(d["lines"])) for d in self.m.doors()], [(2, 2)], "one door, opened from both faces")
        self.assertEqual(self.m.summary()["doors"], 1)
        self.assertIn(2, self.m.edges[0])                   # A -> the door sector: open, though its ceiling is down now
        self.assertNotIn(1, self.m.edges[0])                # A -> B straight: the impassable line
        self.assertIn(0, self.m.edges[3])                   # the ledge -> A: a drop of 64
        self.assertNotIn(3, self.m.edges[0])                # A -> the ledge: a step of 64, more than 24
        self.assertEqual(self.m.path(0, 1), [0, 2, 1])      # A to B through the door
        self.assertIsNone(self.m.path(0, 3), "the ledge is not reached from below")
        self.assertEqual(self.m.summary()["starts_reachable_from_the_first"], 2)

    def test_where_am_i(self):
        self.assertEqual(self.m.locate(10, 10), 0)
        self.assertEqual(self.m.locate(270, 128), 2)
        self.assertEqual(self.m.locate(500, 10), 1)
        self.assertIsNone(self.m.locate(-50, -50))

    def test_a_picture_and_the_command(self):
        svg = self.m.svg()
        self.assertTrue(svg.startswith("<svg") and svg.rstrip().endswith("</svg>"))
        self.assertIn("rocket launcher", svg)
        with tempfile.TemporaryDirectory() as d:
            w = Path(d) / "t.wad"
            w.write_bytes(build())
            self.assertEqual(wadmap.main(["path", "--wad", str(w), "--map", "MAP01", "--from", "10,10", "--to", "500,10", "--json"]), 0)
            self.assertEqual(wadmap.main(["path", "--wad", str(w), "--map", "MAP01", "--from", "10,10", "--to", "100,300"]), 1)

    def test_a_remote_trigger_line_is_not_a_door_and_a_lift_keeps_the_step_limit(self):
        m = self.m
        m.lines[0]["special"], m.lines[0]["tag"] = 86, 0          # a walk-over open line with no tag: it opens nothing
        self.assertEqual([d["sector"] for d in m.doors()], [2])
        m.lift_sectors = {0}                                       # say room A were a lift at floor 0: the ledge (64 up) stays out of reach
        self.assertFalse(m.passable(0, 3))

    def test_broken_wads_are_refused_not_crashed_on(self):
        good = build()
        empty = wad([("MAP01", b""), ("THINGS", b""), ("LINEDEFS", b""), ("SIDEDEFS", b""), ("VERTEXES", b""), ("SECTORS", b"")])
        for bad in (b"", b"XWAD" + good[4:], good[:40], wad([("MAP01", b""), ("THINGS", b"\0" * 7)]), empty):
            with self.assertRaises((wadmap.WadError, struct.error)):
                wadmap.Map(bad, "MAP01")
        with self.assertRaises(wadmap.WadError):
            wadmap.Map(good, "MAP15")


if __name__ == "__main__":
    unittest.main()
