"""The detector (#134): the labels the game draws, and what a robot does with what it sees. No game, no network; the model itself is run only
where numpy and ONNX Runtime are (the image has them: poc-doom DM53)."""
import hashlib
import importlib.util
import json
import random
import struct
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "doom"), str(HERE / "doom" / "detector")]
import brain  # noqa: E402
import brains  # noqa: E402
import detector  # noqa: E402
import labels  # noqa: E402
import replay  # noqa: E402

W, H = 320, 200
HELD = HERE / "doom" / "testdata" / "detector-held.xz"
MODEL = HERE / "doom" / "detector" / "detector.onnx"


def picture(*boxes) -> bytes:
    """A dark frame with boxes (x0, y0, x1, y1, colour)."""
    f = bytearray(bytes((20, 20, 20)) * (W * H))
    for x0, y0, x1, y1, c in boxes:
        for y in range(y0, y1):
            f[(y * W + x0) * 3:(y * W + x1) * 3] = bytes(c) * (x1 - x0)
    return bytes(f)


class Labels(unittest.TestCase):
    def test_what_a_sprite_is(self):
        want = {"PLAYA1": "enemy", "PLAYG8": "enemy", "PLAYH0": "body", "PLAYW0": "body", "SHOTA0": "weapon", "MEDIA0": "item", "ARM1A0": "item",
                "MISLA1": None, "BLUDA0": None, "SHTGA0": None}   # a shot, blood, the gun in the robot's own hand: nothing to find
        self.assertEqual({s: None if labels.kind(s) is None else labels.KINDS[labels.kind(s)] for s in want}, want)

    def test_a_demo_is_for_another_wad_by_its_md5_alone(self):
        old, new = b"one", b"two"
        h = hashlib.md5(old).hexdigest()
        d = b"head" + h.encode() + b"\0" + h.upper().encode() + b"tail"
        got = labels.readdressed(d, old, new)
        n = hashlib.md5(new).hexdigest()
        self.assertEqual(got, b"head" + n.encode() + b"\0" + n.upper().encode() + b"tail")

    def test_the_painted_view_read_back(self):
        p = bytearray(bytes((7, 7, 7)) * (replay.W * replay.H))
        for k, c in enumerate(labels.COLOUR):
            p[3 * (1000 + k):3 * (1000 + k) + 3] = bytes(c)
        got = replay.kinds(bytes(p))
        self.assertEqual((list(got[1000:1005]), sum(1 for v in got if v)), ([1, 2, 3, 4, 5], 5))

    def test_two_pictures_of_one_moment_and_of_another(self):
        rng = random.Random(1)
        real = bytearray(v for _ in range(replay.W * replay.H) for v in [rng.randrange(256)] * 3)
        walls = replay.walls(bytes(real))
        same = bytearray(v for i in range(0, len(real), 3) for v in [labels.grey(*real[i:i + 3])] * 3)
        self.assertEqual(replay.apart(walls, bytes(same)), 0.0)
        self.assertGreater(replay.apart(walls, bytes(same[3 * 7:] + same[:3 * 7])), 0.5)
        for i in replay.SPOTS[:200]:      # things drawn over the walls are not compared
            same[i:i + 3] = bytes((255, 0, 0))
        self.assertEqual(replay.apart(walls, bytes(same)), 0.0)

    def test_the_painted_wad_keeps_its_shape(self):
        """On a WAD of one picture: the pixels of a player are all one colour, the picture's columns as they were."""
        patch = struct.pack("<hhhh", 1, 2, 0, 0) + struct.pack("<i", 12) + bytes((0, 2, 0, 9, 10, 0, 255))
        self.assertEqual(list(labels.pixels(patch, 0)), [(15, 2)])


class Sees(unittest.TestCase):
    def test_the_foe_is_the_biggest_player_and_nothing_else(self):
        f = picture()
        things = [("body", .9, 100, 120, 200, 160), ("item", .9, 150, 90, 170, 110), ("enemy", .5, 40, 80, 44, 88), ("enemy", .6, 200, 70, 220, 110)]
        cols = brain.detected(things, f)
        self.assertAlmostEqual(sum(cols) / len(cols), 210)
        self.assertEqual(len(cols), 25)                             # half its box, a sample per 4 x 4 pixels: what `fire` calls near
        self.assertEqual(brain.detected(things[:2], f), [])
        self.assertEqual(len(brain.detected(things[2:3], f)), brain.TARGET_MIN)   # far away, and a target all the same

    def test_a_teammate_is_no_foe(self):
        f = picture((200, 70, 220, 110, (255, 0, 255)))
        things = [("enemy", .9, 200, 70, 220, 110), ("enemy", .6, 60, 80, 70, 100)]
        self.assertAlmostEqual(sum(brain.detected(things, f, team=True)) / len(brain.detected(things, f, team=True)), 65)
        self.assertAlmostEqual(sum(brain.detected(things, f)) / len(brain.detected(things, f)), 210)

    def test_it_aims_at_who_the_detector_sees_in_any_colour(self):
        class Eyes:
            def look(self, frame):
                return [("enemy", .8, 240, 70, 260, 110)]
        f = picture((240, 70, 260, 110, (120, 80, 40)))            # a player in brown: the colour rule is blind to it
        plain = brain.Brain("tactical", rng=random.Random(1), team=False)
        plain.decide(f)
        self.assertNotEqual(plain.state, "fight")
        b = brain.Brain("detector", rng=random.Random(1), team=False)
        b.eyes = Eyes()
        keys = b.decide(f)
        self.assertEqual((b.state, brain.RIGHT in keys), ("fight", True))

    def test_the_house_can_choose_it(self):
        cfg = brains.load(HERE / "brains.yaml")
        self.assertEqual(cfg["profiles"]["detector"]["level"], 4)
        self.assertEqual(brains.split("detector:normal", cfg["profiles"]), ("detector", "normal"))

    def test_its_client_asks_for_no_colour(self):
        s = (HERE / "doom" / "client.sh").read_text()
        self.assertRegex(s, r'"\$\{BRAIN:-\}" != detector \] \|\| TEAMARGS=\(\)')

    def test_every_file_of_it_is_in_the_image_and_in_its_name(self):
        build, cf = ((HERE / "doom" / n).read_text() for n in ("build.sh", "Containerfile"))
        for f in ("detector.py", "detector.onnx", "detector.json"):
            self.assertEqual((build.count(f"detector/{f}"), cf.count(f"detector/{f}")), (2, 1), f)
        self.assertIn("python3-onnxruntime", cf)


class Pictures(unittest.TestCase):
    def test_kept_and_read_back(self):
        import tempfile
        view = bytes(range(256)) * (detector.W * detector.H * 3 // 256)
        with tempfile.TemporaryDirectory() as d:
            detector.keep(Path(d) / "p.xz", [(view, [("enemy", 1, 2, 3, 4)]), (view, [])])
            self.assertEqual(detector.kept(Path(d) / "p.xz"), [(view, [("enemy", 1, 2, 3, 4)]), (view, [])])

    def test_what_right_means(self):
        truth = [[("enemy", 100, 50, 120, 90), ("item", 10, 100, 16, 106)]]
        seen = [[("enemy", .9, 102, 52, 121, 88), ("enemy", .8, 101, 50, 119, 90), ("item", .4, 12, 101, 19, 109), ("body", .2, 0, 0, 9, 9)]]
        got = detector.measure(seen, truth, 0.3)
        self.assertEqual((got["enemy"], got["item"], got["body"]["precision"]),   # the same player found twice is one right and one wrong
                         ({"things": 1, "precision": 0.5, "recall": 1.0, "in_reach": 1.0}, {"things": 1, "precision": 1.0, "recall": 1.0}, None))


class Model(unittest.TestCase):
    def test_the_file_is_the_one_its_card_measures(self):
        card = json.loads(MODEL.with_suffix(".json").read_text())
        self.assertEqual(hashlib.sha256(MODEL.read_bytes()).hexdigest(), card["sha256"])
        self.assertLess(MODEL.stat().st_size, 1_000_000)
        self.assertTrue(card["held"] and all(h["pictures"] for h in card["held"].values()))

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "no numpy here")
    def test_a_thing_is_the_peak_of_its_neighbours(self):
        import numpy as np
        s, b = np.zeros((5, 42, 80), np.float32), np.full((4, 42, 80), 6, np.float32)
        s[0, 20, 40], s[0, 20, 41], s[3, 5, 0] = 0.9, 0.6, 0.4
        got = detector.peaks(np, s, b, 0.3)
        self.assertEqual([(k, x0, y0, x1, y1) for k, _, x0, y0, x1, y1 in got], [("enemy", 156, 76, 168, 88), ("item", 0, 16, 8, 28)])

    @unittest.skipUnless(importlib.util.find_spec("numpy") and importlib.util.find_spec("onnxruntime"), "no ONNX Runtime here")
    def test_it_finds_the_players_in_pictures_it_never_learned_from(self):
        eyes, pics = detector.Detector(), detector.kept(HELD)
        got = detector.measure([eyes.look(v) for v, _ in pics], [t for _, t in pics], eyes.least)
        self.assertGreaterEqual(got["enemy"]["things"], 10)
        self.assertGreaterEqual(min(got["enemy"]["precision"], got["enemy"]["recall"]), 0.6)

    @unittest.skipUnless(importlib.util.find_spec("numpy") and importlib.util.find_spec("onnxruntime"), "no ONNX Runtime here")
    def test_a_changed_model_is_refused(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            m = Path(d) / "detector.onnx"
            m.write_bytes(MODEL.read_bytes() + b"x")
            m.with_suffix(".json").write_text(MODEL.with_suffix(".json").read_text())
            self.assertRaisesRegex(ValueError, "not the model", detector.Detector, m)


if __name__ == "__main__":
    unittest.main()
