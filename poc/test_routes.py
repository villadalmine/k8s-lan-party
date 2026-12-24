#!/usr/bin/env python3
"""poc/doom/routes.py (#189): a way that keeps a player's width from the walls, and the guide that picks where to go. A small WAD: room A
(0..256) and room B (288..544) joined by a door 64 units wide, and a ledge north of A, 64 up: dropped from, never climbed. The lab walks the
real MAP15."""
import math
import random
import struct
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "doom"))
sys.path.insert(0, str(HERE))
import brain  # noqa: E402
import routes  # noqa: E402
import wadmap  # noqa: E402
from test_brain import rec  # noqa: E402
from test_tactics import seen  # noqa: E402
from test_team import MAGENTA, paint  # noqa: E402
from test_wadmap import wad  # noqa: E402

THINGS = [(48, 48, 11), (500, 48, 11), (500, 208, 82), (48, 208, 2012), (240, 240, 2018), (128, 288, 2001)]


def build(things=THINGS) -> wadmap.Map:
    """Each room's lines go round it clockwise: a line's front is on its right, as map editors draw them."""
    walls = [((0, 0), (0, 256), 0, None, 0), ((0, 256), (256, 256), 0, 3, 0), ((256, 256), (256, 160), 0, None, 0), ((256, 160), (256, 96), 0, 2, 1),
             ((256, 96), (256, 0), 0, None, 0), ((256, 0), (0, 0), 0, None, 0),
             ((288, 0), (288, 96), 1, None, 0), ((288, 96), (288, 160), 1, 2, 1), ((288, 160), (288, 256), 1, None, 0), ((288, 256), (544, 256), 1, None, 0),
             ((544, 256), (544, 0), 1, None, 0), ((544, 0), (288, 0), 1, None, 0),
             ((256, 160), (288, 160), 2, None, 0), ((288, 96), (256, 96), 2, None, 0),
             ((0, 256), (0, 320), 3, None, 0), ((0, 320), (256, 320), 3, None, 0), ((256, 320), (256, 256), 3, None, 0)]
    verts = sorted({p for w in walls for p in w[:2]})
    sides, lines = [], []
    for p, q, front, back, special in walls:
        ends = []
        for s in (front, back):
            ends.append(-1 if s is None else len(sides))
            if s is not None:
                sides.append(s)
        lines.append((verts.index(p), verts.index(q), 1 if back is None else 0, special, 0, *ends))
    sectors = [(0, 128), (0, 128), (0, 0), (64, 192)]
    return wadmap.Map(wad([("MAP01", b""), ("THINGS", b"".join(struct.pack("<hhhhh", x, y, 0, t, 7) for x, y, t in things)),
                           ("LINEDEFS", b"".join(struct.pack("<hhhhhhh", *ln) for ln in lines)),
                           ("SIDEDEFS", b"".join(struct.pack("<hh8s8s8sh", 0, 0, b"-", b"-", b"-", s) for s in sides)),
                           ("VERTEXES", b"".join(struct.pack("<hh", *p) for p in verts)),
                           ("SECTORS", b"".join(struct.pack("<hh8s8shhh", f, c, b"F", b"C", 160, 0, 0) for f, c in sectors))]), "MAP01")


class Walk(unittest.TestCase):
    def setUp(self):
        self.g = routes.Grid(build())

    def test_the_grid_knows_the_floor_and_keeps_off_the_walls(self):
        for (x, y), s in {(100, 100): 0, (400, 100): 1, (272, 128): 2, (100, 288): 3}.items():
            self.assertEqual(self.g.sector.get(self.g.cell(x, y)), s, (x, y))
        for c in self.g.sector:
            x, y = self.g.middle(c)
            self.assertTrue(x >= 16 and y >= 16 and x <= 528, "a player's box fits")
        self.assertNotIn(self.g.cell(272, 40), self.g.sector, "between the rooms, inside the wall")

    def test_the_way_goes_through_the_door_and_every_step_can_be_walked(self):
        far, came = self.g.costs(48, 48)
        way = self.g.way(came, self.g.near(500, 208, far))
        self.assertTrue(any(256 <= x <= 288 and 112 <= y <= 144 for x, y in way), way)
        for a, b in zip(way, way[1:]):
            self.assertTrue(self.g.straight(a, b), (a, b))
        self.assertGreater(far[self.g.near(500, 208, far)], math.dist((48, 48), (500, 208)) - 40)
        self.assertFalse(self.g.straight((48, 48), (400, 48)), "a wall is between")

    def test_a_look_tells_what_stops_a_rocket_and_where_a_lower_floor_is(self):
        self.assertTrue(self.g.stops(128, 200, 90, 100), "a ledge higher than the rocket")
        self.assertFalse(self.g.stops(128, 288, 270, 100), "off the ledge")
        self.assertTrue(self.g.stops(200, 128, 0, 100), "a door, maybe closed")
        self.assertFalse(self.g.stops(200, 128, 0, 100, True), "a foe seen through it says it is open")
        self.assertTrue(self.g.stops(200, 154, 0, 100), "the jamb, 6 to the side of the aim: a rocket is 22 wide")
        self.g.map.sectors[2]["ceiling"], self.g.map.door_sectors = 36, set()
        self.assertTrue(self.g.stops(200, 128, 0, 100), "a gap lower than the rocket's top")
        self.assertTrue(self.g.over(128, 288, 270, 0.3))
        self.assertFalse(self.g.over(128, 288, 270, 0.8), "so near this floor at its edge that a body on it is what is seen")
        self.assertFalse(self.g.over(128, 288, 270, 1.0), "steep: this floor, before the edge")
        self.assertFalse(self.g.over(128, 200, 90, 0.1) or self.g.over(48, 48, 0, 0.1), "a ledge above, a wall")
        self.g._crossed = lambda *a: [(100, 0, 1), (200, 1, 2), (900, 2, None)]   # from floor 0 over floor 1 to floor 2, as the lines say
        for floors, slope, low in (((0, -64, 0), 0.08, False), ((0, -64, 0), 0.4, False), ((0, -64, 0), 0.24, True), ((0, 24, -64), 0.1, False), ((0, 24, -64), 0.0, True)):
            for s, f in zip(self.g.map.sectors, floors):
                s["floor"], s["ceiling"] = f, 192
            self.assertEqual(self.g.over(0, 0, 0, slope), low, (floors, slope))

    def test_a_ledge_is_dropped_from_and_never_climbed(self):
        up = self.g.near(128, 288)
        self.assertNotIn(up, self.g.costs(48, 48)[0])
        self.assertIn(self.g.near(48, 48), self.g.costs(128, 288)[0])

    def test_a_segment_through_a_box(self):
        self.assertTrue(routes.touches(0, 0, 10, 10, 4, 4, 6, 6))
        self.assertFalse(routes.touches(0, 4, 10, 4, 4, 4, 6, 6), "along its edge is not inside")
        self.assertFalse(routes.touches(0, 0, 1, 10, 4, 4, 6, 6))


class Goals(unittest.TestCase):
    def guide(self, things=THINGS):
        return routes.Guide(routes.Grid(build(things)), random.Random(1))

    def walk(self, g, x, y, state, seconds, now=0.0, speed=60):
        names = []
        for _ in range(int(seconds * 5)):
            r = g.lead(x, y, state, now)
            now += 0.2
            if r is None:
                continue
            if g.goal is not None:
                n = g.items[g.goal]["name"] if g.goal < len(g.items) else "post"
                names += [n] if names[-1:] != [n] else []
            d = min(speed, r[1])
            x, y = x + d * math.cos(math.radians(r[0])), y + d * math.sin(math.radians(r[0]))
        return names, (x, y), now

    def test_what_it_needs_first_and_never_twice_at_once(self):
        names, _, _ = self.walk(self.guide(), 48, 48, {"health": 100, "armour": 0}, 12)
        self.assertEqual(set(names[:2]), {"super shotgun", "green armour"})
        self.assertEqual([n for n in names[2:] if n != "post"], [], "taken, or not needed: a round of the posts")
        names, _, _ = self.walk(self.guide(), 48, 48, {"health": 20, "armour": 100}, 2)
        self.assertEqual(names[0], "medikit")
        names, _, _ = self.walk(self.guide(), 48, 48, {}, 12)
        self.assertNotIn("medikit", names, "no reading of its health: it does not guess")

    def test_what_is_out_of_reach_is_not_a_goal(self):
        names, _, _ = self.walk(self.guide(), 48, 48, {"health": 100, "armour": 100}, 60)
        self.assertNotIn("shotgun", names, "on the ledge")
        self.assertIn("post", names, "there is always somewhere to go")

    def test_two_teammates_go_for_different_things(self):
        seen_ = {"health": 100, "armour": 100}
        first = []
        for share in (0, 1):
            g = routes.Guide(routes.Grid(build([(48, 48, 11), (240, 60, 2001), (240, 200, 2001)])), random.Random(1), share=share)
            g.lead(48, 128, seen_, 0.0)
            first.append(g.goal)
        self.assertEqual(sorted(first), [0, 1])

    def test_after_a_death_it_needs_a_weapon_again(self):
        g = self.guide()
        self.walk(g, 48, 48, {"health": 100, "armour": 100}, 12)
        g.reborn()
        names, _, _ = self.walk(g, 48, 48, {"health": 100, "armour": 100}, 2, now=100.0)
        self.assertEqual(names[0], "super shotgun")

    def test_stuck_it_presses_use_and_goes_another_way(self):
        g = self.guide()
        used = [g.lead(200, 128, {"health": 100, "armour": 100}, i * 0.2)[2] for i in range(20)]
        self.assertTrue(1 <= sum(used) <= 3, used)
        self.assertGreaterEqual(g.count["stuck"], 1)
        self.assertTrue(g.avoid)

    def test_a_fight_is_not_time_stuck(self):
        g = self.guide()
        g.lead(200, 128, {}, 0.0)
        g.chase(200, 128, 0.0, 3.0)   # three seconds of fight on the same spot, then the foe steps out of sight
        way, far, use = g.lead(200, 128, {}, 3.0)
        self.assertEqual((use, g.count["stuck"], g.goal), (False, 0, None))
        self.assertGreater(far, 100, "after the foe")

    def test_only_what_the_game_gives_counts_as_taken(self):
        g = self.guide()
        medikit = next(k for k, i in enumerate(g.items) if i["name"] == "medikit")
        g.lead(48, 208, {"health": 100}, 0.0)
        self.assertGreater(g.worth(medikit, {"health": 20}, 5.0), 0, "at full health it stays on the floor")
        g.lead(48, 208, {"health": 60}, 6.0)
        self.assertEqual(g.worth(medikit, {"health": 20}, 7.0), 0)
        shotgun = next(k for k, i in enumerate(g.items) if i["name"] == "shotgun")
        g.lead(128, 252, {}, 8.0)
        self.assertNotIn(shotgun, g.left, "on the ledge above")
        g.lead(128, 290, {}, 9.0)
        self.assertIn(shotgun, g.left)

    def test_a_thing_it_no_longer_needs_when_it_gets_there(self):
        g = self.guide()
        g.lead(48, 128, {"health": 60, "armour": 100}, 0.0)
        g.goal = next(k for k, i in enumerate(g.items) if i["name"] == "medikit")
        g.lead(48, 200, {"health": 100, "armour": 100}, 0.2)
        self.assertEqual((g.count["reached"], g.count["stuck"]), (1, 0))
        self.assertNotIn("medikit", [g.items[k]["name"] for k in g.left if k < len(g.items)], "still there for later")

    def test_a_foe_that_went_out_of_sight_is_followed_and_not_for_long(self):
        g = self.guide()
        g.chase(100, 128, 0.0, 0.0)
        way, far, _ = g.lead(100, 128, {}, 0.1)
        self.assertTrue(way < 10 or way > 350, way)
        self.assertGreater(far, 100)
        g.lead(100, 128, {}, routes.CHASE + 0.2)
        self.assertIsNotNone(g.goal, "back to its own round")
        g.chase(20, 128, 180.0, 9.0)
        self.assertEqual(g.count["chases"], 1, "straight at a wall: nothing to follow")


class Skill(unittest.TestCase):
    """#190: the same brain and the same rules; what changes is how soon it reacts and how exact its hand is."""

    def fight(self, skill, looks=60):
        b = brain.Brain("tactical", rng=random.Random(3), team=False, skill=skill)
        b.decide(rec("a3"), seen(weapon="shotgun"))
        keys = [b.decide(paint(rec("a3" if i % 2 else "a4"), (MAGENTA, 148, 172)), seen(weapon="shotgun")) for i in range(looks)]
        return keys

    def test_the_easier_the_later_it_fires(self):
        first = {s: next(i for i, k in enumerate(self.fight(s)) if brain.FIRE in k) for s in brain.SKILLS}
        self.assertEqual(first, {"easy": 4, "normal": 1, "hard": 0})

    def test_the_easier_the_worse_it_aims(self):
        off = {s: sum(bool(k & {brain.LEFT, brain.RIGHT}) for k in self.fight(s)[5:]) for s in brain.SKILLS}
        self.assertEqual(off["hard"], 0, "on target, it stays on target")
        self.assertGreater(off["normal"], 20)
        self.assertGreaterEqual(off["easy"], off["normal"])
        self.assertRaises(KeyError, brain.Brain, "tactical", skill="god")

    def test_a_foe_glimpsed_is_noticed_only_when_glimpsed_enough(self):
        b = brain.Brain("tactical", rng=random.Random(3), team=False, skill="easy")
        fired = [brain.FIRE in b.decide(paint(rec("a3"), (MAGENTA, 148, 172)) if i % 2 == 0 else rec("a4"), seen(weapon="shotgun")) for i in range(12)]
        self.assertNotIn(True, fired[:8], "seen four times, on and off: not noticed yet")
        self.assertTrue(fired[8], "the fifth time in two seconds")
        b = brain.Brain("tactical", rng=random.Random(3), team=False, skill="easy")
        for i in range(30):   # one glimpse every two seconds
            self.assertNotIn(brain.FIRE, b.decide(paint(rec("a3"), (MAGENTA, 148, 172)) if i % 10 == 0 else rec("a4"), seen(weapon="shotgun")), i)


class Feet(unittest.TestCase):
    def brain(self, at):
        b = brain.Brain("tactical", rng=random.Random(1), team=False)
        b.guide = routes.Guide(routes.Grid(build()), b.rng)
        b.at = at
        return b

    def test_it_turns_to_its_way_and_walks(self):
        b = self.brain((128, 128, 180))
        keys = b.decide(rec("a3"), seen(weapon="shotgun", armour=100))
        self.assertNotIn(brain.FWD, keys, "what it wants is behind")
        self.assertTrue(keys & {brain.LEFT, brain.RIGHT})
        b = self.brain((60, 128, 2))
        self.assertIn(brain.FWD, b.decide(rec("a3"), seen(weapon="shotgun", armour=100)))

    def test_it_walks_its_way_whatever_it_looks_at(self):
        """The keys move it towards its way (within 45 degrees) for any heading, while its look sweeps to both sides."""
        looked = []
        for deg in range(0, 360, 15):
            b = self.brain((60, 128, deg))
            b.guide.lead = lambda *a: (0.0, 300.0, False)
            b.tick, b.tap = deg // 15, None
            keys = b.walk(seen())
            fwd = (brain.FWD in keys) - (brain.BACK in keys)
            right = (brain.SIDES[1] in keys) - (brain.SIDES[0] in keys)
            turn = (brain.RIGHT in keys) - (brain.LEFT in keys)
            held = b.tap is None
            faced = deg - turn * (brain.LOOK_TURN / 2 if held else 0)
            move = faced - math.degrees(math.atan2(right, fwd))
            self.assertTrue(fwd or right, deg)
            self.assertLess(abs((move + 180) % 360 - 180), 46, (deg, keys))
        for t in range(brain.GLANCE[1]):
            looked.append(brain.GLANCE[0] * math.sin(2 * math.pi * t / brain.GLANCE[1]))
        self.assertTrue(max(looked) > 70 and min(looked) < -70)

    def test_before_a_door_it_faces_it(self):
        b = self.brain((200, 128, 75))
        b.guide.lead = lambda *a: (0.0, 300.0, False)
        b.guide.goal, b.guide.blocked, b.tick, b.tap = 0, True, 15, None   # the sweep's far end
        self.assertIn(brain.RIGHT, b.walk(seen()))
        b.at, b.tap = (200, 128, 1), None
        self.assertEqual(b.walk(seen()), {brain.FWD})

    def test_hurt_by_nobody_in_sight_it_flees_when_low_and_a_red_wall_is_no_wound(self):
        hurt, wall = bytearray(rec("a3")), bytearray(rec("a3"))
        for i in range(0, len(hurt), 3):
            hurt[i] = min(255, hurt[i] + 40)
            if i < brain.VIEW_H * brain.W * 3:
                wall[i] = hurt[i]
        for frame, health, state, spin in ((hurt, 20, "flee", 0), (wall, 100, "explore", 0), (hurt, 100, "explore", brain.SPIN - 1)):
            b = self.brain((60, 128, 0))
            b.decide(rec("a3"), seen(weapon="shotgun", armour=100, health=health))
            b.decide(bytes(frame), seen(weapon="shotgun", armour=100, health=health))
            self.assertEqual((b.state, b.spin), (state, spin))

    def test_near_a_wall_it_knows_it_by_the_map(self):
        for at, near in (((60, 128, 180), True), ((60, 128, 0), False)):
            b = self.brain(at)
            b.tick = 10
            b.decide(rec("a3"), seen(weapon="rocket launcher", armour=100))
            self.assertEqual(b.at_wall >= 10, near, at)
        b.at = (60, 128, 0)   # the same place, walking: something is in the way
        b.keys = {brain.FWD}
        b.decide(rec("a4"), seen(weapon="rocket launcher", armour=100))
        self.assertGreaterEqual(b.at_wall, 11)

    def test_beside_a_wall_or_with_its_back_to_one_the_way_ahead_is_open(self):
        g = self.brain((60, 128, 0)).guide.grid
        self.assertFalse(g.stops(60, 12, 0, brain.NEAR), "along the wall, in no walkable cell")
        self.assertTrue(g.stops(60, 12, 270, brain.NEAR))
        b = self.brain((60, 128, 0))
        b.decide(rec("a3"), seen(weapon="rocket launcher", armour=100))
        b.tick, b.at_wall = 20, 0
        for keys in ({brain.BACK}, {brain.SIDES[0]}):
            b.keys = set(keys)
            b.decide(rec("a4"), seen(weapon="rocket launcher", armour=100))
            self.assertEqual(b.at_wall, 0, keys)

    def test_hit_by_nobody_in_sight_it_turns_round(self):
        b = self.brain((60, 128, 0))
        b.decide(rec("a3"), seen(weapon="shotgun", armour=100))
        hurt = bytearray(rec("a3"))
        for i in range(0, len(hurt), 3):
            hurt[i] = min(255, hurt[i] + 40)   # the flash of a wound
        turns = [b.decide(bytes(hurt), seen(weapon="shotgun", armour=100)) & {brain.LEFT, brain.RIGHT}]
        turns += [b.decide(rec("a3"), seen(weapon="shotgun", armour=100)) & {brain.LEFT, brain.RIGHT} for _ in range(6)]
        self.assertEqual(len({frozenset(t) for t in turns}), 1, turns)
        self.assertEqual(len(turns[0]), 1, "always the same way round")
        b.decide(paint(rec("a4"), (MAGENTA, 148, 172)), seen(weapon="shotgun", armour=100))
        self.assertEqual(b.spin, 0, "found")

    def test_a_foe_comes_before_any_way_and_is_followed_when_lost(self):
        b = self.brain((128, 128, 0))
        self.assertIn(brain.FIRE, b.decide(paint(rec("a3"), (MAGENTA, 148, 172)), seen(weapon="shotgun", armour=100)))
        self.assertAlmostEqual((b.foe_at + 180) % 360 - 180, 0, delta=4)
        keys = b.decide(rec("a4"), seen(weapon="shotgun", armour=100))
        self.assertEqual((b.guide.count["chases"], brain.FWD in keys, brain.FIRE in keys), (1, True, False))

    def test_a_new_life_does_not_go_after_the_old_ones_foe(self):
        b = self.brain((128, 128, 0))
        b.decide(paint(rec("a3"), (MAGENTA, 148, 172)), seen(weapon="shotgun", armour=100))
        for _ in range(3):
            b.decide(rec("a4"), seen(health=0, dead=True))
        b.spin = 9   # and it does not go on turning round for who shot it
        b.decide(rec("a4"), seen(health=0, dead=True))
        b.decide(rec("a4"), seen(weapon="shotgun", armour=100))
        self.assertEqual((b.state, b.guide.count["chases"], b.spin), ("explore", 0, 0))

    def test_not_knowing_where_it_is_it_wanders_as_before(self):
        b = self.brain(None)
        self.assertEqual(b.decide(rec("a3"), seen(weapon="shotgun")), {brain.FWD})


class Retreat(unittest.TestCase):
    """#210: told to retreat, it goes for what the game would give it, and never waits on a medikit it cannot take."""

    def test_only_what_it_can_take_and_never_standing(self):
        g = routes.Guide(routes.Grid(build()), random.Random(1))
        g.order = ("retreat", None)
        kinds = {k: it["kind"] for k, it in enumerate(g.items)}
        worth = lambda k, **s: g.worth(k, s, 100.0)  # noqa: E731
        for k, kind in kinds.items():
            if kind == "health":
                self.assertEqual(worth(k, health=100, armour=0), 0.0)
                self.assertEqual(worth(k, health=30, armour=0), 1.0)
            elif kind == "armour":
                self.assertEqual(worth(k, health=100, armour=0), 1.0)
            else:
                self.assertEqual(worth(k, health=30, armour=0), 0.0)
        self.assertIn("health", kinds.values())
        g.choose(48, 200, {"health": 100, "armour": 200}, 100.0)
        self.assertTrue(g.goal is None or g.goal >= len(g.items))
        g.lead(190, 60, {"health": 100, "armour": 200}, 100.0)
        self.assertTrue(g.goal is None or g.goal >= len(g.items))
        g.lead(200, 60, {"health": 20, "armour": 200}, 100.2)
        self.assertEqual(kinds.get(g.goal), "health", "hurt on the way: it turns to the medikit")
        self.assertTrue(any(worth(k, health=100, armour=200) > 0 for k in range(len(g.items), len(g.items) + len(g.posts))))


if __name__ == "__main__":
    unittest.main()
