#!/usr/bin/env python3
"""poc/doom/brain.py's `tactical` profile (#132): the state machine and the weapon's utility on recorded situations. The frames are the
recorded ones (poc/doom/testdata) with, where a player must be in sight, a synthetic block of a player's green (test_brain.py's, said
so); the status bar's reading is given as perception (#130) would read it."""
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "doom"))
sys.path.insert(0, str(HERE))
import brain  # noqa: E402
from test_brain import rec, synthetic_enemy  # noqa: E402


def seen(**kw) -> dict:
    """A reading as perception gives it: the ammo in hand is the counter of the weapon in hand (shells 30, rockets 20, bullets 50)."""
    p = dict(statusbar=True, dead=False, health=100, armour=0, frags=0, bullets=50, shells=30, rockets=20, cells=0, weapon="rocket launcher")
    p.update(kw)
    p.setdefault("ammo", {"rocket launcher": p["rockets"], "shotgun": p["shells"]}.get(p["weapon"], p["bullets"]))
    return p


def number_frags(base: bytes, value: int) -> bytes:
    from test_perception import number
    import perception as pc
    return number(base, value, pc.FIELDS["frags"])


def tactical(seed=1) -> brain.Brain:
    return brain.Brain("tactical", rng=random.Random(seed))


def at(b: brain.Brain, tick: int) -> None:
    """Move the brain's clock so that its next decision is tick `tick` (the weapon is chosen once a second: every 5th tick)."""
    b.tick = tick - 1


FAR = (150, 158)        # a marine far away: 2 columns of samples, about 30 (under CLOSE)
NEAR = (60, 260)        # point-blank: 50 columns, about 750 samples


class Tactics(unittest.TestCase):
    def test_rockets_in_hand_at_a_wall_it_never_fires_and_switches_to_the_shotgun(self):
        b = tactical()
        b.decide(rec("a6"), seen())
        at(b, 5)
        keys = b.decide(rec("a6"), seen())                          # forward did not move the picture: a wall
        self.assertNotIn(brain.FIRE, keys)
        self.assertEqual(keys, {brain.SLOT["shotgun"]}, "the rocket launcher at a wall: the shotgun instead")
        for _ in range(6):
            self.assertNotIn(brain.FIRE, b.decide(rec("a6"), seen()))

    def test_a_point_blank_target_with_rockets_is_not_fired_at_and_far_it_is(self):
        b = tactical()
        b.decide(rec("a3"), seen())
        at(b, 3)
        near = synthetic_enemy(rec("a3"), *NEAR)
        self.assertNotIn(brain.FIRE, b.decide(near, seen()))
        self.assertGreaterEqual(b.count["held"], 1)
        at(b, 5)
        self.assertEqual(b.decide(near, seen()), {brain.SLOT["shotgun"]})
        b = tactical()
        b.decide(rec("a3"), seen())
        at(b, 5)
        keys = b.decide(synthetic_enemy(rec("a4"), *FAR), seen())   # another picture than before: not at a wall
        self.assertIn(brain.FIRE, keys, "a far target: rockets kept and fired")
        self.assertEqual(b.state, "fight")

    def test_low_health_in_danger_flees_backing_away(self):
        b = tactical()
        b.decide(rec("a3"), seen(weapon="shotgun"))
        at(b, 3)
        keys = b.decide(synthetic_enemy(rec("a3"), *FAR), seen(weapon="shotgun", health=20))
        self.assertEqual(b.state, "flee")
        self.assertIn(brain.BACK, keys)
        self.assertIn(brain.FIRE, keys, "the shotgun fires while backing away")

    def test_an_enemy_just_lost_is_searched_for_on_its_side_then_forgotten(self):
        b = tactical()
        b.decide(rec("a3"), seen(weapon="shotgun"))
        at(b, 3)
        b.decide(synthetic_enemy(rec("a3"), 20, 40), seen(weapon="shotgun"))   # on the left
        keys = b.decide(rec("a4"), seen(weapon="shotgun"))
        self.assertEqual((b.state, keys), ("search", {brain.LEFT}))
        for _ in range(brain.MEMORY + 1):
            b.decide(rec("a4"), seen(weapon="shotgun"))
        self.assertEqual(b.state, "explore")

    def test_dead_it_presses_use_and_without_a_reading_it_still_plays(self):
        b = tactical()
        self.assertEqual(b.decide(rec("a9"), None), {brain.USE})
        self.assertEqual(b.state, "dead")
        b = tactical()
        self.assertEqual(b.decide(rec("a3"), None), {brain.FWD}, "no perception yet: it explores, no weapon switch")
        self.assertIn(brain.FIRE, b.decide(None, None) | b.decide(None, None) | b.decide(None, None), "no frames: the old pattern (it fires)")

    def test_exploring_with_another_weapon_does_not_switch_back_and_forth(self):
        b = tactical()
        for t in range(1, 30):
            keys = b.decide(rec("a3") if t % 2 else rec("a4"), seen(weapon="shotgun"))
            self.assertFalse(keys & set(brain.SLOT.values()), f"tick {t}: {keys}")

    def test_rocket_suicides_are_counted_from_the_servers_own_lines_only(self):
        import brains
        log = ("[12:00:01] robot-a should have stood back.\n[12:00:09] robot-b should have stood back.\n"
               "[12:00:10] <CHAT> robot-b: robot-a should have stood back.\nrobot-a should have stood back.\n"
               "robot-a was splattered by robot-b's rocket.\n")
        self.assertEqual((brains.stood_back(log, "robot-a"), brains.stood_back(log, "robot-b")), (2, 1))

    def test_the_review_cases_rockets_are_assumed_when_unsure_and_a_missing_weapon_is_left_out(self):
        near = synthetic_enemy(rec("a3"), *NEAR)
        for p in (None, seen(weapon=None, ammo=20, rockets=20, shells=20), seen(statusbar=False, health=None)):
            b = tactical()
            b.decide(rec("a3"), p)
            at(b, 3)
            self.assertNotIn(brain.FIRE, b.decide(near, p), f"unsure what is in hand ({p and p.get('weapon')}): no fire point-blank")
        b = tactical()                                             # just pressed the rocket launcher's key: rockets for a second
        b.decide(rec("a3"), seen(weapon="shotgun"))
        b.pressed, b.pressed_at = "rockets", 1
        at(b, 3)
        self.assertNotIn(brain.FIRE, b.decide(near, seen(weapon="shotgun")))
        b = tactical()                                             # it presses the shotgun's key and nothing changes: no shotgun
        b.decide(rec("a3"), seen())
        at(b, 5)
        self.assertEqual(b.decide(near, seen()), {brain.SLOT["shotgun"]})
        at(b, 10)
        keys = b.decide(near, seen())
        self.assertIn("shotgun", b.lacks)
        self.assertEqual(keys, {brain.SLOT["chaingun"]}, "the next best weapon it may own")

    def test_a_death_is_counted_once_even_when_the_scoreboard_is_not_red(self):
        import perception as pc
        with tempfile.TemporaryDirectory() as d:
            s = brain.Seen("/nonexistent.wad", os.path.join(d, "p.json"), 1)
            s.font = pc.Font.from_json(str(HERE / "doom" / "testdata" / "stfont.json"))
            scoreboard = bytes(pc.FRAME)                        # no bar, not red: a scoreboard frame (synthetic, said so)
            back = number_frags(rec("a6"), 0)                   # respawned with a9's frags (the recordings are of other moments)
            for f in (rec("a6"), scoreboard, rec("a9"), scoreboard, back):
                s.frame(f)
            self.assertEqual((s.count["deaths"], s.count["pickups"]), (1, 0), "one death; the respawn's full health is no pickup")

    def test_every_profile_the_brain_runs_is_one_the_pod_accepts(self):
        """DM48 found it: pod.sh checked its own list (pattern, random, reflex) and refused tactical. Every RUNS profile must pass it."""
        import re
        import brains
        m = re.search(r'\[\[ "\$brain" =~ \^\(([a-z|]+)\)\$ \]\]', (HERE / "doom" / "pod.sh").read_text())
        self.assertIsNotNone(m)
        self.assertEqual(set(m.group(1).split("|")), set(brains.RUNS))

    def test_183_the_brain_decides_at_fps_whatever_the_grabber_hands_over(self):
        """#183: ffmpeg handed 20 frames a second in a pod's first session; the brain decides at 5, by the clock."""
        import random as _r
        pace = brain.Pace(5)
        fast = sum(pace.due(i * 0.05) for i in range(200))           # 10 s of frames at 20 a second
        self.assertTrue(48 <= fast <= 52, fast)
        pace, rng = brain.Pace(5), _r.Random(7)
        on_time = sum(pace.due(i * 0.2 + rng.uniform(-0.03, 0.03)) for i in range(50))   # 10 s at 5 a second, jittered
        self.assertEqual(on_time, 50, "frames at fps are never dropped")
        pace = brain.Pace(5)
        self.assertTrue(pace.due(0.0))
        self.assertTrue(pace.due(3.0), "after a stall the next frame is decided on at once")
        self.assertFalse(pace.due(3.05))

    def test_brains_yaml_has_tactical_at_level_3(self):
        import brains
        cfg = brains.load(HERE / "brains.yaml")
        self.assertEqual(cfg["profiles"]["tactical"]["level"], 3)
        self.assertIn("tactical", brains.RUNS)


if __name__ == "__main__":
    unittest.main()
