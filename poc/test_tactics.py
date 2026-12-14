#!/usr/bin/env python3
"""poc/doom/brain.py's `tactical` profile (#132): the state machine and the weapon's utility on recorded situations. The frames are the
recorded ones (poc/doom/testdata) with, where a player must be in sight, a synthetic block of a player's green (test_brain.py's, said
so); the status bar's reading is given as perception (#130) would read it."""
import random
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "doom"))
sys.path.insert(0, str(HERE))
import brain  # noqa: E402
from test_brain import rec, synthetic_enemy  # noqa: E402


def seen(**kw) -> dict:
    p = dict(statusbar=True, dead=False, health=100, armour=0, frags=0, ammo=20, bullets=50, shells=20, rockets=20, cells=0,
             weapon="rocket launcher")
    p.update(kw)
    return p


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

    def test_brains_yaml_has_tactical_at_level_3(self):
        import brains
        cfg = brains.load(HERE / "brains.yaml")
        self.assertEqual(cfg["profiles"]["tactical"]["level"], 3)
        self.assertIn("tactical", brains.RUNS)


if __name__ == "__main__":
    unittest.main()
