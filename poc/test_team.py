#!/usr/bin/env python3
"""poc/doom/brain.py's `team` profile (#133): friend and foe on screen, no shot at or through a teammate, following, the team chat. The
two frames are recorded from a real team deathmatch (poc/doom/testdata: a teammate in magenta; a foe in green)."""
import json
import random
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "doom"))
sys.path.insert(0, str(HERE))
import brain  # noqa: E402
import brains  # noqa: E402
from test_brain import rec  # noqa: E402
from test_tactics import seen  # noqa: E402

GREEN, MAGENTA = (64, 207, 0), (159, 0, 155)


def paint(base: bytes, *things) -> bytes:
    """(colour, x0, x1) from row 60 to 130 on a recorded corridor."""
    f = bytearray(base)
    for colour, x0, x1 in things:
        for y in range(60, 130):
            f[(y * brain.W + x0) * 3:(y * brain.W + x1) * 3] = bytes(colour) * (x1 - x0)
    return bytes(f)


def shotgun():
    return seen(weapon="shotgun")


class Team(unittest.TestCase):
    def brain(self):
        b = brain.Brain("team", rng=random.Random(1))
        b.decide(rec("a3"), shotgun())
        b.called_at = b.tick                       # not a tick to call on: the keys are the decision's own
        return b

    def test_recorded_frames_tell_a_teammate_from_a_foe(self):
        mate, foe = brain.features(rec("team-mate"), None), brain.features(rec("team-foe"), None)
        self.assertGreater(len(mate["friends"]), 20)
        self.assertLess(len(mate["cols"]), brain.TARGET_MIN, "a teammate is no target")
        self.assertGreater(len(foe["cols"]), brain.TARGET_MIN)
        self.assertEqual(foe["friends"], [])

    def test_a_teammate_is_no_wound_and_no_death_however_near(self):
        self.assertLess(brain.features(rec("team-mate"), None)["red"], brain.HIT_RED)
        for x0, x1 in ((110, 210), (0, 320)):
            f = bytearray(rec("a3"))
            for y in range(0, brain.VIEW_H):
                f[(y * brain.W + x0) * 3:(y * brain.W + x1) * 3] = bytes(MAGENTA) * (x1 - x0)
            for profile in ("team", "tactical", "reflex"):
                b = brain.Brain(profile, rng=random.Random(1))
                b.decide(rec("a3"), shotgun())
                self.assertNotIn(brain.USE, b.decide(bytes(f), shotgun()), (profile, x0))
                self.assertEqual((b.count["hits"], b.state), (0, "explore"), (profile, x0))
        self.assertGreaterEqual(brain.features(paint(rec("a9"), (MAGENTA, 140, 180)), None)["red"], brain.DEAD_RED, "dead beside a teammate is dead")

    def test_with_no_side_it_never_calls(self):
        b = brain.Brain("team", rng=random.Random(1), team=False)   # an ordinary deathmatch: F9 and F10 would open the game's own menus
        for i in range(60):
            keys = b.decide(paint(rec("a3"), (GREEN, 140 + i % 20, 180)), dict(shotgun(), health=12 if i % 2 else 90))
            self.assertFalse(keys & set(brain.CALLS.values()), i)

    def test_the_map_has_nothing_of_the_teammates_colour(self):
        for a in ("a3", "a4", "a6", "a8", "a9"):
            self.assertEqual(brain.features(rec(a), None)["friends"], [], a)

    def test_a_foe_alone_is_fired_at_and_one_behind_a_teammate_is_not(self):
        self.assertIn(brain.FIRE, self.brain().decide(paint(rec("a3"), (GREEN, 140, 180)), shotgun()))
        for mate in ((150, 170), (100, 120), (200, 220)):     # in front, and beside the shot, where the pellets spread
            keys = self.brain().decide(paint(rec("a3"), (GREEN, 140, 180), (MAGENTA, *mate)), shotgun())
            self.assertNotIn(brain.FIRE, keys, mate)
            self.assertIn(brain.STRAFE, keys, "a step aside for a clear shot")
        self.assertIn(brain.FIRE, self.brain().decide(paint(rec("a3"), (GREEN, 140, 180), (MAGENTA, 280, 300)), shotgun()), "far to the side")

    def test_a_teammate_just_seen_there_still_holds_the_fire(self):
        b = self.brain()
        b.decide(paint(rec("a3"), (MAGENTA, 150, 170)), shotgun())
        for i in range(brain.WARY - 1):
            self.assertNotIn(brain.FIRE, b.decide(paint(rec("a3"), (GREEN, 140 + i, 180)), shotgun()), i)
        fired = [brain.FIRE in b.decide(paint(rec("a3"), (GREEN, 140 + i, 180)), shotgun()) for i in range(4)]
        self.assertIn(True, fired)

    def test_never_a_rocket_with_a_teammate_in_sight(self):
        b = self.brain()
        self.assertNotIn(brain.FIRE, b.decide(paint(rec("a3"), (GREEN, 150, 158), (MAGENTA, 280, 300)), seen()))

    def test_it_follows_a_teammate_for_a_while_then_goes_its_own_way(self):
        b, follows, away = self.brain(), 0, 0
        for i in range(brain.FOLLOW + 30):
            b.called_at = b.tick
            keys = b.decide(paint(rec("a3" if i % 2 else "a4"), (MAGENTA, 220, 228)), shotgun())
            follows += keys == {brain.FWD, brain.RIGHT}
            away += keys == {brain.LEFT}
        self.assertGreaterEqual(follows, brain.FOLLOW - 10)
        self.assertGreater(away, 0)

    def test_with_the_launcher_and_a_teammate_in_sight_it_takes_another_weapon(self):
        b = self.brain()
        b.tick = 4                                              # weapons are chosen on every fifth tick
        self.assertEqual(b.decide(paint(rec("a3"), (GREEN, 150, 158), (MAGENTA, 280, 300)), seen()), {brain.SLOT["shotgun"]})
        b = self.brain()
        b.tick = 4                                              # the same with them in the line of fire: the key is pressed, no step aside eats it
        self.assertEqual(b.decide(paint(rec("a3"), (GREEN, 150, 158), (MAGENTA, 130, 145)), seen()), {brain.SLOT["shotgun"]})

    def test_the_first_look_after_a_respawn_already_spares_a_teammate(self):
        b = self.brain()
        b.state = "dead"
        self.assertNotIn(brain.FIRE, b.decide(paint(rec("a3"), (GREEN, 140, 180), (MAGENTA, 150, 170)), shotgun()))

    def test_two_teammates_apart_leave_a_clear_shot_between_them(self):
        self.assertIn(brain.FIRE, self.brain().decide(paint(rec("a3"), (GREEN, 150, 170), (MAGENTA, 10, 30), (MAGENTA, 290, 310)), shotgun()))

    def test_with_no_frames_it_never_fires(self):
        b = self.brain()
        self.assertFalse(any(brain.FIRE in b.decide(None) for _ in range(60)))

    def test_it_calls_an_enemy_once_in_five_seconds_and_help_when_hurt(self):
        b = brain.Brain("team", rng=random.Random(1))
        b.decide(rec("a3"), shotgun())
        said = [brain.CALLS["enemy here"] in b.decide(paint(rec("a3"), (GREEN, 140 + i, 180)), shotgun()) for i in range(20)]
        self.assertEqual(sum(said), 1)
        b = brain.Brain("team", rng=random.Random(1))
        self.assertIn(brain.CALLS["need help"], b.decide(paint(rec("a3"), (GREEN, 140, 180)), dict(shotgun(), health=12)))
        b = brain.Brain("team", rng=random.Random(1))
        self.assertFalse(any(brain.CALLS["need help"] in b.decide(rec("a3" if i % 2 else "a4"), dict(shotgun(), health=12)) for i in range(60)),
                         "hurt but alone: nothing to call about")

    def test_a_call_makes_it_look_around(self):
        b = self.brain()
        b.hear([("robot-b", "enemy here")])
        self.assertEqual(b.decide(rec("a4"), shotgun()), {b.seen_side})
        at = b.heard_at
        for i in range(30):
            b.decide(rec("a3" if i % 2 else "a4"), shotgun())
            b.hear([("robot-b", "need help")])
        self.assertEqual(b.heard_at, at, "the same trouble said again does not keep it turning")

    def test_without_teammates_it_plays_as_tactical(self):
        t, m = brain.Brain("tactical", rng=random.Random(3)), brain.Brain("team", rng=random.Random(3))
        for i in range(60):
            m.called_at = m.tick
            f = paint(rec("a3" if i % 2 else "a4"), (GREEN, 200, 216)) if i % 20 < 4 else rec("a3" if i % 2 else "a4")
            self.assertEqual(t.decide(f, seen()), m.decide(f, seen()), i)


class Close(unittest.TestCase):
    """A player point-blank, drawn in magenta, fills the view: neither a wound nor a death, also for the status bar's reading (#188)."""

    def test_the_status_bars_reading_does_not_call_it_a_death(self):
        import perception
        frame = paint(rec("a3"), (MAGENTA, 95, 225))
        self.assertLess(perception.red(frame), brain.HIT_RED)
        self.assertGreaterEqual(perception.red(paint(rec("a9"), (MAGENTA, 140, 180))), brain.DEAD_RED, "dead beside a player is dead")

    def test_the_step_aside_is_held_for_the_whole_look(self):
        b = brain.Brain("team")
        for foe in ((146, 154), (166, 174)):
            keys = b.decide(paint(rec("a3"), (GREEN, *foe), (MAGENTA, 156, 164)), shotgun())
            if brain.STRAFE in keys:
                self.assertIsNone(b.tap)


class TeamChat(unittest.TestCase):
    def test_teammates_calls_only_new_whole_lines_never_its_own(self):
        p = Path(tempfile.mkdtemp()) / "odamex.log"
        p.write_text("robot-b: enemy here\n")
        r = brain.GameLog(str(p), "robot-a")
        self.assertEqual(r.read(), [], "said before this session")
        with p.open("a") as f:
            f.write("robot-b: enemy here\nrobot-a: need help\nrobot-b: hello there\nYou got the shotgun!\ncarmack: need he")
        self.assertEqual(r.read(), [("robot-b", "enemy here")])
        with p.open("a") as f:
            f.write("lp\n")
        self.assertEqual(r.read(), [("carmack", "need help")], "a person on the team counts too")
        self.assertEqual(r.read(), [])
        self.assertEqual(brain.GameLog(str(p) + ".none", "x").read(), [])

    def test_client_sh_binds_each_call_to_the_key_the_brain_presses(self):
        sh = (HERE / "doom" / "client.sh").read_text()
        self.assertEqual({w: k.upper() for k, w in re.findall(r'\+bind (f\d+) "say_team ([a-z ]+)"', sh)}, brain.CALLS)


class House(unittest.TestCase):
    LOG = ("[22:07:47] robot-b gets a frag for the other team.\n[22:07:50] robot-a mows down a teammate.\n[22:08:00] robot-b checks his glasses.\n"
           "[22:08:09] robot-c chewed on robot-a's boomstick.\n[22:08:10] <CHAT> robot-a: robot-a loses another friend.\n")

    def test_team_kills_are_the_killers_and_nobodys_death_or_frag(self):
        self.assertEqual([brains.team_kills(self.LOG, r) for r in ("robot-a", "robot-b", "robot-c")], [1, 2, 0])
        self.assertEqual(brains.score(self.LOG, "robot-a"), (1, 0))
        self.assertEqual(brains.score(self.LOG, "robot-b"), (0, 0))

    def test_a_team_match_plays_team_unless_the_host_chose(self):
        st = Path(tempfile.mkdtemp())
        cfg = brains.load(HERE / "brains.yaml")
        self.assertEqual(brains.effective(cfg, st, {})["robot-a"][0], "tactical:normal")
        (st / "house").mkdir()
        (st / "house" / "mode").write_text("team\n")
        (st / "house" / "brains.json").write_text(json.dumps({"robot-b": "tactical"}))
        self.assertEqual({r: p for r, (p, _) in brains.effective(cfg, st, {}).items()}, {"robot-a": "team", "robot-b": "tactical"})
        self.assertEqual(brains.effective(cfg, st, {}, match="dm")["robot-a"][0], "tactical:normal", "the match that runs wins over the next one's mode")

    def test_a_team_match_has_room_for_two_robots_more_and_a_deathmatch_the_same_quota_as_before(self):
        import watcher
        def cpu(team):
            q = next(o for o in watcher.manifests({}, True, team)["items"] if o["kind"] == "ResourceQuota")
            return q["spec"]["hard"]["limits.cpu"], q["spec"]["hard"]["pods"]
        self.assertEqual((cpu(False), cpu(True)), (("3000m", "10"), ("3800m", "12")))

    def test_the_pods_of_a_team_match(self):
        def pod(*a):
            return subprocess.run([str(HERE / "doom" / "pod.sh"), *a], capture_output=True, text=True)
        self.assertIn("TEAM=red BRAIN=tactical PATTERN=c", pod("bot", "img", "c", "tactical", "red").stdout)
        self.assertNotIn("TEAM=", pod("bot", "img", "a", "tactical").stdout)
        self.assertIn("GAME=team exec server.sh", pod("server", "img", "team").stdout)
        self.assertIn("command: [server.sh]", pod("server", "img").stdout)
        self.assertEqual([pod("bot", "img", "a", "team", "green").returncode, pod("server", "img", "ctf").returncode], [2, 2])


if __name__ == "__main__":
    unittest.main()
