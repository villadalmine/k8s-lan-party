#!/usr/bin/env python3
"""Routes a robot can walk (#189, level 3 of the robot brains ladder #128): a grid laid over the map's lines, so the way keeps a player's width
from the walls. wadmap.py's graph says which room leads to which; this says where to put the feet.

    routes.py --from X,Y --to X,Y [--wad /opt/wad/freedm.wad] [--map MAP15]     the way, as points to walk to in a straight line

A cell is walkable when a player standing on its middle (a box of 32 units) touches no line that stops them. From a cell to the next: a step
up of at most 24 units, any step down, 56 units of room; a closed door counts as open (the robot presses Use). Standard library only."""
from __future__ import annotations

import argparse
import heapq
import math
import sys
from pathlib import Path

import wadmap

CELL, RADIUS = 32, 16
ROUND = ((1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0), (1, 1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (-1, -1, 1.414))


def touches(x1: float, y1: float, x2: float, y2: float, left: float, low: float, right: float, high: float) -> bool:
    """Whether the segment has a point strictly inside the box (Liang-Barsky)."""
    t0, t1, dx, dy = 0.0, 1.0, x2 - x1, y2 - y1
    for p, q in ((-dx, x1 - left), (dx, right - x1), (-dy, y1 - low), (dy, high - y1)):
        if p == 0:
            if q <= 0:
                return False
        else:
            r = q / p
            if p < 0:
                t0 = max(t0, r)
            else:
                t1 = min(t1, r)
    return t0 < t1


EYES = 41   # units: a player's eyes over the floor


class Grid:
    def __init__(self, m: wadmap.Map):
        self.map = m
        xs, ys = [v[0] for v in m.vertexes], [v[1] for v in m.vertexes]
        self.x0, self.y0 = min(xs), min(ys)
        self.nx, self.ny = (max(xs) - self.x0) // CELL + 1, (max(ys) - self.y0) // CELL + 1
        self.sector: dict[tuple[int, int], int] = {}
        self.next: dict[tuple[int, int], list] = {}   # filled as it is asked
        for j in range(self.ny):
            self._row(j)
        for ln in m.lines:
            self._wall(ln)

    def middle(self, c: tuple[int, int]) -> tuple[float, float]:
        return self.x0 + (c[0] + 0.5) * CELL, self.y0 + (c[1] + 0.5) * CELL

    def cell(self, x: float, y: float) -> tuple[int, int]:
        return int((x - self.x0) // CELL), int((y - self.y0) // CELL)

    def _row(self, j: int) -> None:
        """The sector under each cell's middle: the one east of the nearest line to its west (a line's front is on its right)."""
        y, cuts = self.y0 + (j + 0.5) * CELL + 0.01, []
        for ln in self.map.lines:
            (x1, y1), (x2, y2) = self.map.vertexes[ln["v1"]], self.map.vertexes[ln["v2"]]
            if (y1 > y) != (y2 > y):
                cuts.append((x1 + (x2 - x1) * (y - y1) / (y2 - y1), ln["front"] if y2 > y1 else ln["back"]))
        cuts.sort(key=lambda c: c[0])
        k, east = 0, None
        for i in range(self.nx):
            x = self.x0 + (i + 0.5) * CELL
            while k < len(cuts) and cuts[k][0] <= x:
                east, k = cuts[k][1], k + 1
            if east is not None:
                self.sector[i, j] = east

    def _wall(self, ln: dict) -> None:
        """A line nobody crosses takes away the cells whose middle is nearer to it than a player's half width."""
        a, b = ln["front"], ln["back"]
        if a is not None and b is not None and not ln["flags"] & wadmap.IMPASSABLE and (a == b or self.map.passable(a, b) or self.map.passable(b, a)):
            return
        (x1, y1), (x2, y2) = self.map.vertexes[ln["v1"]], self.map.vertexes[ln["v2"]]
        lo, hi = self.cell(min(x1, x2) - RADIUS, min(y1, y2) - RADIUS), self.cell(max(x1, x2) + RADIUS, max(y1, y2) + RADIUS)
        for i in range(lo[0], hi[0] + 1):
            for j in range(lo[1], hi[1] + 1):
                x, y = self.middle((i, j))
                if (i, j) in self.sector and touches(x1, y1, x2, y2, x - RADIUS, y - RADIUS, x + RADIUS, y + RADIUS):
                    del self.sector[i, j]

    def step(self, a: tuple[int, int], b: tuple[int, int]) -> bool:
        s, t = self.sector.get(a), self.sector.get(b)
        return s is not None and t is not None and (s == t or self.map.passable(s, t))

    def beside(self, it: dict, far: dict) -> tuple[int, int] | None:
        """The cell to take an item from: the nearest a player gets to, on the item's own floor (one on a ledge is not taken from below)."""
        if it["sector"] is None:
            return None
        floor = self.map.sectors[it["sector"]]["floor"]
        return self.near(it["x"], it["y"], {c: 0 for c in self.box(it["x"], it["y"])
                                            if c in far and abs(self.map.sectors[self.sector[c]]["floor"] - floor) <= wadmap.STEP})

    def box(self, x: float, y: float) -> list:
        c = self.cell(x, y)
        return [(i, j) for i in range(c[0] - 2, c[0] + 3) for j in range(c[1] - 2, c[1] + 3) if (i, j) in self.sector]

    def near(self, x: float, y: float, among: dict | None = None) -> tuple[int, int] | None:
        """The walkable cell (one of `among`: those a player can get to) nearest to a point: a player pressed against a wall, or an item in
        a corner, is in none."""
        ring = [c for c in self.box(x, y) if among is None or c in among]
        return min(ring, key=lambda q: math.dist(self.middle(q), (x, y)), default=None)

    def around(self, c: tuple[int, int]) -> list:
        if c not in self.next:
            self.next[c] = list(self._around(c))
        return self.next[c]

    def _around(self, c: tuple[int, int]):
        for dx, dy, cost in ROUND:
            n = c[0] + dx, c[1] + dy
            if self.step(c, n) and (not (dx and dy) or (self.step(c, (c[0] + dx, c[1])) and self.step(c, (c[0], c[1] + dy))
                                                        and self.step((c[0] + dx, c[1]), n) and self.step((c[0], c[1] + dy), n))):
                yield n, cost

    def costs(self, x: float, y: float, avoid: frozenset = frozenset()) -> tuple[dict, dict]:
        """From here to everywhere (Dijkstra): the distance in map units, and the cell each was reached from."""
        start = self.near(x, y)
        if start is None:
            return {}, {}
        far, came, todo = {start: 0.0}, {}, [(0.0, start)]
        while todo:
            d, c = heapq.heappop(todo)
            if d > far[c]:
                continue
            for n, cost in self.around(c):
                g = d + cost * CELL * (4 if n in avoid else 1)
                if g < far.get(n, math.inf):
                    far[n], came[n] = g, c
                    heapq.heappush(todo, (g, n))
        return far, came

    def way(self, came: dict, to: tuple[int, int]) -> list[tuple[float, float]]:
        out = [to]
        while out[-1] in came:
            out.append(came[out[-1]])
        return [self.middle(c) for c in out[::-1]]

    def _crossed(self, x: float, y: float, deg: float, reach: float) -> list:
        """The lines a look from (x, y) crosses, nearest first: (distance, the sector on this side, the one beyond; None: outside)."""
        dx, dy, out = math.cos(math.radians(deg)), math.sin(math.radians(deg)), []
        for ln in self.map.lines:
            (x1, y1), (x2, y2) = self.map.vertexes[ln["v1"]], self.map.vertexes[ln["v2"]]
            across = dx * (y2 - y1) - dy * (x2 - x1)
            if not across:
                continue
            t = ((x1 - x) * (y2 - y1) - (y1 - y) * (x2 - x1)) / across
            if 0 <= t <= reach and 0 <= ((x1 - x) * dy - (y1 - y) * dx) / across <= 1:
                out.append((t, ln["front"], ln["back"]) if across < 0 else (t, ln["back"], ln["front"]))   # the front is on a line's right
        return sorted(out, key=lambda c: c[0])

    def stops(self, x: float, y: float, deg: float, reach: float, seen: bool = False) -> bool:
        """Whether a rocket (22 wide, 8 tall) fired that way hits the map within `reach`: a wall, a corner, a ledge, a lintel. By the lines,
        not the cells: beside a wall a player stands in no walkable cell, and the way along it is open. A door is open when a foe is
        `seen` straight ahead: nobody is seen through a closed one."""
        first = self._crossed(x, y, deg, math.inf)[:1]
        if not first or first[0][1] is None:
            return bool(first)
        z = self.map.sectors[first[0][1]]["floor"] + 32   # where Doom starts a missile
        sx, sy = -math.sin(math.radians(deg)), math.cos(math.radians(deg))
        for off in (0, -11, 11):
            for _, here, there in self._crossed(x + off * sx, y + off * sy, deg, reach):
                if here is None or there is None:
                    return True
                if not (seen and there in self.map.door_sectors) and not self.map.sectors[there]["floor"] <= z <= self.map.sectors[there]["ceiling"] - 8:
                    return True
        return False

    def over(self, x: float, y: float, deg: float, slope: float) -> bool:
        """Whether a look that way, going down `slope` a unit, ends on (or at a wall of) a floor more than a step lower than this one, and
        leaves every higher floor on its way more than a body's height (16) over it: a body lies on none of them."""
        mine = None
        for t, here, there in self._crossed(x, y, deg, math.inf):
            if here is None:
                return False
            floor = self.map.sectors[here]["floor"]
            mine = floor if mine is None else mine
            low, z = floor < mine - wadmap.STEP, mine + EYES - t * slope
            if z <= floor + (0 if low else 16):   # it ends here, or so near this floor that a body on it is what is seen
                return low
            if there is None:
                return low
            if there not in self.map.door_sectors and not self.map.sectors[there]["floor"] < z < self.map.sectors[there]["ceiling"]:
                return low
        return False

    def straight(self, a: tuple[float, float], b: tuple[float, float]) -> bool:
        """Whether a player walks from a to b in a straight line: every cell on it can be stepped into from the one before."""
        n = max(1, round(math.dist(a, b) / (CELL / 2)))
        last = self.near(*a)
        for k in range(1, n + 1):
            c = self.cell(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n)
            if c != last:
                if last is None or not self.step(last, c):
                    return False
                last = c
        return True


WEAPON = {"super shotgun": 3.0, "chaingun": 2.2, "shotgun": 2.0, "rocket launcher": 1.0, "plasma rifle": 3.0}   # what each is worth, once a life
GONE = 40.0      # s: an item taken, or found missing, is not gone for again before this
REACHED = 40     # units: an item is taken by walking over it
STUCK = 1.2      # s on the way without moving: a door (Use), then another way
CHASE = 4.0      # s: how long a foe that went out of sight is followed
NEEDS = {"stimpack": ("health", 100), "medikit": ("health", 100), "green armour": ("armour", 100), "blue armour": ("armour", 200)}   # the game gives it below this


class Guide:
    """Where to go next, and which way that is from here. It knows the map everybody has, its own place, its own status bar and what it
    walked over: nothing of where the others are but the direction one was last seen in."""

    def __init__(self, grid: Grid, rng, share: int | None = None):
        """`share`: in a team, 0 or 1. Of what two teammates could both go for, each prefers every second one, with nothing to agree on."""
        self.grid, self.rng, self.share = grid, rng, share
        self.items = [i for i in grid.map.items() if i["kind"] in ("health", "armour") or i["name"] in WEAPON]
        self.posts = [i for i in grid.map.items() if i["type"] == 11]   # where players appear: a round to make when nothing is needed
        self.left: dict[int, float] = {}      # an item or a post, and when it was last walked over
        self.goal, self.points, self.since = None, [], 0.0
        self.still, self.still_at, self.avoid = None, 0.0, set()
        self.led_at, self.blocked = 0.0, False
        self.chasing = 0.0
        self.order: tuple | None = None       # #210: what an agent told it: (go|hunt|hold|retreat, the item to go to)
        self.count = {"goals": 0, "reached": 0, "stuck": 0, "chases": 0}

    def reborn(self) -> None:
        self.left = {k: t for k, t in self.left.items() if not (k < len(self.items) and self.items[k]["kind"] == "weapon")}
        self.goal, self.points, self.avoid = None, [], set()

    def worth(self, k: int, seen: dict, now: float) -> float:
        gone = now - self.left.get(k, -1e9)
        if self.order is not None:            # #210: an agent's order decides what is worth going to
            do, to = self.order
            if do == "go":
                return 1.0 if k == to else 0.0
            if do == "retreat" and k < len(self.items):   # only what the game would give it: a medikit at full health stays on the floor
                return 1.0 if self.items[k]["kind"] in ("health", "armour") and gone >= GONE and self.given(k, seen) else 0.0
            if do == "retreat":                   # nothing to pick up: it keeps moving
                return 0.001 + 0.02 * min(1.0, gone / GONE)
            if do == "hunt" and k < len(self.items):
                return 0.0                    # the round of the posts, nothing on the way
        if k >= len(self.items):              # a post is always worth a little: the one not seen for longest
            return 0.01 + 0.6 * min(1.0, gone / GONE)
        if gone < GONE:
            return 0.0
        it, health, armour = self.items[k], seen.get("health"), seen.get("armour")
        if it["kind"] == "weapon":
            return 0.0 if k in self.left else WEAPON[it["name"]]
        if it["kind"] == "health":
            return (100 - health) / 25 if isinstance(health, int) and health < 90 else 0.0
        return 1.5 if isinstance(armour, int) and armour < 50 else 0.0

    def thing(self, k: int) -> dict:
        return self.items[k] if k < len(self.items) else self.posts[k - len(self.items)]

    def place(self, k: int) -> tuple[int, int]:
        it = self.thing(k)
        return it["x"], it["y"]

    def choose(self, x: float, y: float, seen: dict, now: float) -> None:
        far, came = self.grid.costs(x, y, frozenset(self.avoid))
        best, self.goal, self.points = 0.0, None, []
        for k in range(len(self.items) + len(self.posts)):
            worth = self.worth(k, seen, now)
            if self.share is not None and k % 2 != self.share:
                worth /= 3
            c = self.grid.beside(self.thing(k), far) if worth else None
            if c is not None and worth / (far[c] + 300) > best:
                best, self.goal, to = worth / (far[c] + 300), k, c
        if self.goal is not None:
            self.points, self.since = self.grid.way(came, to)[1:] + [self.place(self.goal)], now
            self.count["goals"] += 1

    def chase(self, x: float, y: float, deg: float, now: float) -> None:
        """A foe went out of sight that way: to the last point in a straight line towards it."""
        last = None
        for d in range(CELL, 1500, CELL):
            p = x + d * math.cos(math.radians(deg)), y + d * math.sin(math.radians(deg))
            if not self.grid.straight((x, y), p):
                break
            last = p
        if last:
            self.goal, self.points, self.since, self.chasing = None, [last], now, now
            self.count["chases"] += 1

    def on(self, k: int, x: float, y: float) -> bool:
        """Standing on it: on this floor, not under a ledge that holds it."""
        if math.dist((x, y), self.place(k)) >= REACHED:
            return False
        m, it, here = self.grid.map, self.thing(k), self.grid.map.locate(x, y)
        return here is None or it["sector"] is None or abs(m.sectors[here]["floor"] - m.sectors[it["sector"]]["floor"]) <= wadmap.STEP

    def given(self, k: int, seen: dict) -> bool:
        """The game gives it: a medikit stays on the floor at full health."""
        it = self.thing(k)
        have = seen.get(NEEDS[it["name"]][0]) if k < len(self.items) and it["name"] in NEEDS else None
        return not isinstance(have, int) or have < NEEDS[it["name"]][1]

    def lead(self, x: float, y: float, seen: dict | None, now: float) -> tuple[float, float, bool] | None:
        """(the heading to walk in, the distance to that point, whether to press Use), or None with nowhere to go."""
        if now - self.led_at > 0.5:           # it was fighting, not walking: that time is not time stuck, nor spent on the way
            self.still, self.since = None, self.since + now - self.led_at
        self.led_at = now
        for k in range(len(self.items) + len(self.posts)):
            if self.on(k, x, y):
                if self.given(k, seen or {}):
                    self.left[k] = now
                if k == self.goal:   # there, whether it still needs it or not
                    self.count["reached"] += 1
                    self.goal, self.points = None, []
        if self.goal is None and self.points and (now - self.chasing > CHASE or math.dist((x, y), self.points[0]) < REACHED):
            self.points = []
        use = False
        if self.still is None or math.dist(self.still, (x, y)) > 24 or not self.points:
            self.still, self.still_at = (x, y), now
        elif now - self.still_at > STUCK:
            self.count["stuck"] += 1
            use, self.still_at = True, now
            near = self.grid.cell(*self.points[0])
            self.avoid |= {(near[0] + i, near[1] + j) for i in (-1, 0, 1) for j in (-1, 0, 1)}
            if self.goal is not None and now - self.since > 15:   # not worth more of its time
                self.left[self.goal] = now
            self.goal, self.points = None, []
        self.blocked = bool(self.points) and now - self.still_at > 0.5   # about to be stuck: face the way, for Use to open what is there
        if len(self.avoid) > 60:
            self.avoid = set()
        if self.order is not None and self.order[0] == "retreat" and self.goal is not None and self.goal >= len(self.items) \
                and any(self.worth(k, seen or {}, now) for k in range(len(self.items))):
            self.goal, self.points = None, []     # on its way to nowhere in particular, and now something would help it
        if not self.points:
            self.choose(x, y, seen or {}, now)
        if not self.points:
            return None
        while len(self.points) > 1 and (math.dist((x, y), self.points[0]) < CELL or self.grid.straight((x, y), self.points[1])):
            self.points.pop(0)
        px, py = self.points[0]
        return math.degrees(math.atan2(py - y, px - x)) % 360, math.dist((x, y), (px, py)), use


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--wad", default="/opt/wad/freedm.wad")
    ap.add_argument("--map", default="MAP15")
    ap.add_argument("--from", dest="src", type=wadmap.point, required=True)
    ap.add_argument("--to", dest="dst", type=wadmap.point, required=True)
    a = ap.parse_args(argv)
    try:
        g = Grid(wadmap.Map(Path(a.wad).read_bytes(), a.map))
    except (OSError, wadmap.WadError) as e:
        print(f"routes: {e}", file=sys.stderr)
        return 2
    far, came = g.costs(*a.src)
    to = g.near(*a.dst, far)
    if to is None:
        print("no way")
        return 1
    print(f"{far[to]:.0f} units: " + " ".join(f"{x:.0f},{y:.0f}" for x, y in g.way(came, to)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
