#!/usr/bin/env python3
"""#177, where am I: from the robot's own game log (Odamex's idmypos) to the arrow on its driver's map: brain.py, the streamer's channel, drive.py."""
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
for d in ("doom", "page", "."):
    sys.path.insert(0, str(HERE / d))
import brain  # noqa: E402
import drive  # noqa: E402
import streamer  # noqa: E402
import wadmap  # noqa: E402
from test_wadmap import build  # noqa: E402

LINE = "ang=40960;x,y,z=(100,-30,-64)\n"          # as Odamex 12.3.0 prints it (hu_stuff.cpp): the heading in 65536ths of a turn


class Robot(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def test_its_own_log_says_where_it_stands_and_faces(self):
        log = self.d / "odamex.log"
        log.write_text("")
        g = brain.GameLog(str(log), "robot-a")
        self.assertEqual((g.read(), g.where), ([], None))
        with log.open("a") as f:
            f.write("ang=0;x,y,z=(1,2,3)\nrobot-b: enemy here\n" + LINE + "<CHAT> x: ang=0;x,y,z=(9,9,9)\nang=16384;x,y")
        self.assertEqual(g.read(), [("robot-b", "enemy here")])
        self.assertEqual(g.where, (100, -30, 225), "the last whole line of the game's own; never what somebody typed")
        self.assertEqual((g.read(), g.where), ([], None), "a game that printed nothing since the last look has no place")

    def test_the_host_reads_one_line_with_the_sector_and_the_place_on_the_picture(self):
        wad = self.d / "m.wad"
        wad.write_bytes(build())
        m = wadmap.Map(build(), "MAP01")
        x, y = next(iter(m.centres.values()))
        w = brain.Where(str(wad), str(self.d / "where.json"), "MAP01")
        out = w.put((x, y, 90), 0.0)
        self.assertEqual(out["sector"], m.locate(x, y))
        text = (self.d / "where.json").read_text()
        self.assertEqual((text.count("\n"), json.loads(text)), (1, out))
        self.assertIsNone(w.put((x + 1, y, 90), 0.3), "at most twice a second")
        self.assertIsNotNone(w.put((x + 1, y, 90), 0.6))
        self.assertIsNone(brain.Where(str(self.d / "none.wad"), "/nonexistent/x").put((1, 1, 0), 0.0), "no map: the robot plays on")

    def test_the_place_on_the_picture_is_the_pictures_own(self):
        import re
        m = wadmap.Map(build(), "MAP01")
        svg = m.svg()
        w, h = (float(v) for v in re.search(r'viewBox="0 0 ([0-9.]+) ([0-9.]+)"', svg).groups())
        it = next(i for i in m.items() if i["kind"] in ("weapon", "start"))
        px, py = m.on_picture(it["x"], it["y"])
        dots = [(float(a), float(b)) for a, b in re.findall(r'<circle cx="([-0-9.]+)" cy="([-0-9.]+)"', svg)]
        self.assertTrue(any(abs(px / 1000 * w - a) < w / 900 and abs(py / 1000 * h - b) < h / 900 for a, b in dots), (px, py, w, h, dots))


class Host(unittest.TestCase):
    def test_the_channel_brings_the_position_back_and_an_old_one_is_not_used(self):
        t = [0.0]
        class P:
            stdin, stdout = io.StringIO(), io.StringIO('\n{"px": 400, "py": 250, "deg": 90}\nnot json\n{"px": 4000, "py": 1, "deg": 9}\n{"px": 1}\n')
            def poll(self): return None
        ch = streamer.KeyChannel("kc", "pod", popen=lambda *a, **k: P(), clock=lambda: t[0])
        for _ in range(100):
            if ch.where():
                break
            time.sleep(0.01)
        self.assertEqual(ch.where(), (400, 250, 90), "only a whole, sane line")
        t[0] = 4
        self.assertIsNone(ch.where())


    def test_the_pod_sends_a_fresh_place_and_never_an_old_one(self):
        import os, subprocess
        d = Path(tempfile.mkdtemp())
        f = d / "where.json"
        script = streamer.KeyChannel.SCRIPT.replace("/tmp/", f"{d}/")
        def said():
            p = subprocess.Popen(["sh", "-c", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            line = p.stdout.readline()
            p.stdin.close()
            p.wait(5)
            p.stdout.close()
            return line.strip()
        f.write_text('{"px": 1}\n')
        self.assertEqual(said(), '{"px": 1}')
        os.utime(f, (time.time() - 10,) * 2)
        self.assertEqual(said(), "", "the last session's place")


class Page(unittest.TestCase):
    def setUp(self):
        self.t = [100.0]
        self.d = drive.Drive({"drive_state_per_second": 10 ** 6}, clock=lambda: self.t[0])
        self.d.state(True)

    def test_only_the_robots_driver_is_told_and_only_while_fresh(self):
        tok, st = self.d.claim("1.1.1.1", "robot-a", True)
        self.assertIsNone(st["at"])
        self.d.at("robot-a:400,250,90;robot-b:1,2,3")
        self.assertEqual(self.d.status(tok, "1.1.1.1")["session"]["at"], [400, 250, 90])
        other = self.d.status(None, "2.2.2.2")
        self.assertNotIn("400", json.dumps(other), "nobody else sees where it is")
        self.assertNotIn("400", json.dumps(self.d.state(True)))
        self.t[0] += 6
        self.d.state(True)
        self.assertIsNone(self.d.status(tok, "1.1.1.1")["session"]["at"])

    def test_nothing_but_three_numbers_of_a_house_robot_is_taken(self):
        for bad in ("robot-c:1,1,1", "robot-a:1001,1,1", "robot-a:1,1,360", "robot-a:1,1", "carmack:1,1,1", "robot-a:-1,1,1", "robot-a:1,1,1<b>"):
            with self.assertRaises(drive.DriveRefusal, msg=bad) as e:
                self.d.at(bad)
            self.assertEqual(e.exception.status, 400)


if __name__ == "__main__":
    unittest.main()
