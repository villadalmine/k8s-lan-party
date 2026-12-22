#!/usr/bin/env python3
"""The map as a graph, read from the WAD (#131, level 2 of the robot brains ladder #128): FreeDM is free and in the image, the same file
every player has, so a robot that knows it knows nothing a player could not.

    wadmap.py summary [--wad /opt/wad/freedm.wad] [--map MAP15] [--json]   things by kind, doors, sectors, the navigation graph
    wadmap.py path    [--wad ...] [--map ...] --from X,Y --to X,Y [--json]  an A* path between two points, as sectors and waypoints
    wadmap.py svg     [--wad ...] [--map ...] --out <file.svg>              a picture of the map and its graph (docs/ROBOT-BRAINS.md)

What it reads, in Doom's classic map format: THINGS (weapons, ammo, health, armour, powerups, player and deathmatch starts), LINEDEFS
with their specials (doors, lifts), SIDEDEFS, VERTEXES and SECTORS (floor and ceiling heights). The navigation graph's nodes are the
sectors; an edge joins two sectors that share a two-sided line a player can cross: not flagged impassable, a step up of at most 24 units,
room for a player's 56 units of height. A door's sector (its ceiling at its floor while closed) counts as open. Where am I: the sector
whose outline holds the point. Standard library only; the WAD is read, never written.
"""
from __future__ import annotations

import argparse
import heapq
import json
import math
import struct
import sys
from pathlib import Path

STEP, HEIGHT = 24, 56   # a player climbs 24 units at once and needs 56 of room (Doom's own numbers)

# THINGS types (Doom II's, which FreeDM uses): what a robot would go for, and where players appear
KINDS = {
    "weapon": {2001: "shotgun", 82: "super shotgun", 2002: "chaingun", 2003: "rocket launcher", 2004: "plasma rifle", 2005: "chainsaw",
               2006: "BFG"},
    "ammo": {2007: "clip", 2048: "box of bullets", 2008: "shells", 2049: "box of shells", 2010: "rocket", 2046: "box of rockets",
             2047: "cell", 17: "cell pack", 8: "backpack"},
    "health": {2011: "stimpack", 2012: "medikit", 2014: "health bonus", 2013: "soulsphere", 83: "megasphere"},
    "armour": {2015: "armour bonus", 2018: "green armour", 2019: "blue armour"},
    "powerup": {2022: "invulnerability", 2023: "berserk", 2024: "invisibility", 2025: "radiation suit", 2026: "computer map", 2045: "light goggles"},
    "start": {1: "player 1 start", 2: "player 2 start", 3: "player 3 start", 4: "player 4 start", 11: "deathmatch start"},
}
KIND_OF = {t: (k, name) for k, types in KINDS.items() for t, name in types.items()}
# LINEDEF specials (Doom's). Manual doors: the door is the sector on the line's back side. Remote doors (walk, switch, gun): the
# sectors with the line's tag. Close-only specials (3, 42, 50, 75, 107, 110, 113, 116) open nothing and are left out. Keyed doors
# (26-28, 32-34, 99, 133-137) count as open: no key logic yet.
MANUAL_DOORS = {1, 26, 27, 28, 31, 32, 33, 34, 117, 118}
REMOTE_DOORS = {2, 4, 16, 29, 46, 61, 63, 76, 86, 90, 99, 103, 105, 106, 108, 109, 111, 112, 114, 115, 133, 134, 135, 136, 137}
DOORS = MANUAL_DOORS | REMOTE_DOORS
LIFTS = {10, 21, 53, 62, 87, 88, 120, 121, 122, 123}
IMPASSABLE = 0x0001
PAD = 64   # the picture's margin, map units


class WadError(Exception):
    pass


def lumps(data: bytes, mapname: str) -> dict:
    """The lumps of one map: its marker is followed by THINGS, LINEDEFS, SIDEDEFS, VERTEXES, ..., SECTORS (classic format)."""
    if len(data) < 12:
        raise WadError("not a WAD")
    kind, n, off = struct.unpack_from("<4sii", data, 0)
    if kind not in (b"IWAD", b"PWAD") or n < 0 or off < 12 or off + 16 * n > len(data):
        raise WadError("not a WAD")
    entries = [struct.unpack_from("<ii8s", data, off + 16 * i) for i in range(n)]
    names = [e[2].rstrip(b"\0").decode("ascii", "replace") for e in entries]
    if mapname not in names:
        raise WadError(f"no {mapname} in the WAD")
    i = names.index(mapname)
    out = {}
    for j in range(i + 1, min(i + 11, n)):
        pos, size, _ = entries[j]
        if names[j] in out or names[j].startswith("MAP") or (names[j][:1] == "E" and names[j][1:2].isdigit()):
            break
        if pos < 0 or size < 0 or pos + size > len(data):
            raise WadError(f"{names[j]} lies outside the file")
        out[names[j]] = data[pos:pos + size]
    for need in ("THINGS", "LINEDEFS", "SIDEDEFS", "VERTEXES", "SECTORS"):
        if need not in out:
            raise WadError(f"{mapname} has no {need} (only the classic Doom map format is read)")
    return out


def records(blob: bytes, fmt: str) -> list[tuple]:
    size = struct.calcsize(fmt)
    if len(blob) % size:
        raise WadError("a lump's size is not a whole number of records")
    return [struct.unpack_from(fmt, blob, k) for k in range(0, len(blob), size)]


class Map:
    def __init__(self, data: bytes, mapname: str = "MAP15"):
        lp = lumps(data, mapname)
        self.name = mapname
        self.vertexes = records(lp["VERTEXES"], "<hh")
        if not self.vertexes or not lp["LINEDEFS"] or not lp["SECTORS"]:
            raise WadError(f"{mapname} has no vertexes, lines or sectors")
        self.things = [{"x": x, "y": y, "angle": a, "type": t, "flags": f} for x, y, a, t, f in records(lp["THINGS"], "<hhhhh")]
        self.sides = [{"sector": s} for *_, s in records(lp["SIDEDEFS"], "<hh8s8s8sh")]
        self.sectors = [{"floor": fl, "ceiling": ce, "special": sp, "tag": tg} for fl, ce, _, _, _, sp, tg in records(lp["SECTORS"], "<hh8s8shhh")]
        self.lines = []
        nv, ns, nsec = len(self.vertexes), len(self.sides), len(self.sectors)
        for v1, v2, flags, special, tag, right, left in records(lp["LINEDEFS"], "<hhhhhhh"):
            if not (0 <= v1 < nv and 0 <= v2 < nv):
                raise WadError("a line names a vertex that does not exist")
            sec = []
            for side in (right, left):
                if side == -1:   # no side (0xFFFF read as signed); indices past 32767 read negative and are refused below
                    sec.append(None)
                elif 0 <= side < ns and 0 <= self.sides[side]["sector"] < nsec:
                    sec.append(self.sides[side]["sector"])
                else:
                    raise WadError("a line names a side or a sector that does not exist")
            self.lines.append({"v1": v1, "v2": v2, "flags": flags, "special": special, "tag": tag, "front": sec[0], "back": sec[1]})
        # a sector a door line opens: the sector on the line's back side (Doom's manual doors), or the tagged ones (remote doors)
        self.door_sectors = set()
        for ln in self.lines:
            if ln["special"] in MANUAL_DOORS and ln["back"] is not None:
                self.door_sectors.add(ln["back"])
            elif ln["special"] in REMOTE_DOORS and ln["tag"]:
                self.door_sectors.update(i for i, s in enumerate(self.sectors) if s["tag"] == ln["tag"])
        self.lift_sectors = {i for ln in self.lines if ln["special"] in LIFTS and ln["tag"] for i, s in enumerate(self.sectors) if s["tag"] == ln["tag"]}
        self.edges = self._edges()
        self.centres = self._centres()

    # --- what is where ------------------------------------------------------------------------------------------------------------
    def items(self) -> list[dict]:
        out = []
        for t in self.things:
            kind, name = KIND_OF.get(t["type"], ("other", str(t["type"])))
            out.append({"kind": kind, "name": name, "type": t["type"], "x": t["x"], "y": t["y"], "sector": self.locate(t["x"], t["y"])})
        return out

    def doors(self) -> list[dict]:
        """One entry per door: a door sector, with the lines that open it (a manual door has one on each face)."""
        out: dict[int, dict] = {}
        for i, ln in enumerate(self.lines):
            if ln["special"] in MANUAL_DOORS and ln["back"] is not None:
                targets = [ln["back"]]
            elif ln["special"] in REMOTE_DOORS and ln["tag"]:
                targets = [k for k, s in enumerate(self.sectors) if s["tag"] == ln["tag"]]
            else:
                continue
            for sec in targets:
                d = out.setdefault(sec, {"sector": sec, "lines": [], "special": ln["special"]})
                d["lines"].append(i)
        return sorted(out.values(), key=lambda d: d["sector"])

    def mid(self, i: int) -> tuple[float, float]:
        ln = self.lines[i]
        (x1, y1), (x2, y2) = self.vertexes[ln["v1"]], self.vertexes[ln["v2"]]
        return (x1 + x2) / 2, (y1 + y2) / 2

    # --- the navigation graph -----------------------------------------------------------------------------------------------------
    def _floor_ceiling(self, s: int) -> tuple[int, int]:
        sec = self.sectors[s]
        if s in self.door_sectors:   # a closed door has its ceiling at its floor: count it open (a player opens it)
            return sec["floor"], max(sec["ceiling"], sec["floor"] + HEIGHT)
        return sec["floor"], sec["ceiling"]

    def passable(self, a: int, b: int) -> bool:
        """From sector a into sector b: a step up of at most STEP (any step down), room for HEIGHT."""
        fa, ca = self._floor_ceiling(a)
        fb, cb = self._floor_ceiling(b)
        room = min(ca, cb) - max(fa, fb) >= HEIGHT
        if a in self.lift_sectors:   # a lift's floor moves between its top and its lowest neighbour's floor: off it, a step from either
            low = min(self.sectors[n]["floor"] for n in self._neighbours(a)) if self._neighbours(a) else fa
            return (fb - fa <= STEP or fb - low <= STEP) and min(ca, cb) - max(min(fa, low), fb) >= HEIGHT
        if b in self.lift_sectors:   # onto a lift: its top or its bottom within a step
            low = min(self.sectors[n]["floor"] for n in self._neighbours(b)) if self._neighbours(b) else fb
            return (fb - fa <= STEP or low - fa <= STEP) and room
        return fb - fa <= STEP and room

    def _neighbours(self, s: int) -> set[int]:
        return {x for ln in self.lines for x in (ln["front"], ln["back"]) if s in (ln["front"], ln["back"]) and x not in (None, s)}

    def _edges(self) -> dict[int, set[int]]:
        e: dict[int, set[int]] = {i: set() for i in range(len(self.sectors))}
        for ln in self.lines:
            a, b = ln["front"], ln["back"]
            if a is None or b is None or a == b or ln["flags"] & IMPASSABLE:
                continue
            if self.passable(a, b):
                e[a].add(b)
            if self.passable(b, a):
                e[b].add(a)
        return e

    def _centres(self) -> dict[int, tuple[float, float]]:
        """A sector's waypoint: the mean of its lines' ends (not a true centroid). A sector drawn as several separate pieces is one node:
        a path may jump between its pieces (MAP15 has four such sectors; its starts stay reachable when they are split)."""
        pts: dict[int, list] = {}
        for ln in self.lines:
            for s in (ln["front"], ln["back"]):
                if s is not None:
                    pts.setdefault(s, []).extend([self.vertexes[ln["v1"]], self.vertexes[ln["v2"]]])
        return {s: (sum(p[0] for p in v) / len(v), sum(p[1] for p in v) / len(v)) for s, v in pts.items()}

    def locate(self, x: float, y: float) -> int | None:
        """Where am I: the sector whose outline holds (x, y), by the even-odd rule over its own lines (the smallest if nested)."""
        hits = []
        for s in range(len(self.sectors)):
            inside = False
            for ln in self.lines:
                if s not in (ln["front"], ln["back"]) or ln["front"] == ln["back"]:
                    continue
                (x1, y1), (x2, y2) = self.vertexes[ln["v1"]], self.vertexes[ln["v2"]]
                if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                    inside = not inside
            if inside:
                hits.append(s)
        if not hits:
            return None
        return min(hits, key=lambda s: self._area(s))

    def _area(self, s: int) -> float:
        xs = [self.vertexes[ln[k]] for ln in self.lines if s in (ln["front"], ln["back"]) for k in ("v1", "v2")]
        if not xs:
            return float("inf")
        return (max(p[0] for p in xs) - min(p[0] for p in xs)) * (max(p[1] for p in xs) - min(p[1] for p in xs))

    def path(self, a: int, b: int) -> list[int] | None:
        """A* over the sectors, the straight distance between their centres as cost and heuristic."""
        if a is None or b is None:
            return None
        dist = lambda u, v: math.dist(self.centres.get(u, (0, 0)), self.centres.get(v, (0, 0)))  # noqa: E731
        best = {a: 0.0}
        came: dict[int, int] = {}
        todo = [(dist(a, b), a)]
        while todo:
            _, u = heapq.heappop(todo)
            if u == b:
                out = [u]
                while u in came:
                    u = came[u]
                    out.append(u)
                return out[::-1]
            for v in self.edges.get(u, ()):
                g = best[u] + dist(u, v)
                if g < best.get(v, float("inf")):
                    best[v], came[v] = g, u
                    heapq.heappush(todo, (g + dist(v, b), v))
        return None

    def reachable(self, a: int) -> set[int]:
        seen, todo = {a}, [a]
        while todo:
            for v in self.edges.get(todo.pop(), ()):
                if v not in seen:
                    seen.add(v)
                    todo.append(v)
        return seen

    def summary(self) -> dict:
        items = self.items()
        count: dict[str, int] = {}
        for it in items:
            count[it["kind"]] = count.get(it["kind"], 0) + 1
        starts = [it["sector"] for it in items if it["type"] == 11 and it["sector"] is not None]
        from_first = self.reachable(starts[0]) if starts else set()
        return {"map": self.name, "sectors": len(self.sectors), "lines": len(self.lines), "things": len(self.things), "by_kind": count,
                "weapons": sorted({it["name"] for it in items if it["kind"] == "weapon"}), "doors": len(self.doors()),
                "graph_edges": sum(len(v) for v in self.edges.values()),
                "deathmatch_starts": len(starts), "starts_reachable_from_the_first": sum(1 for s in starts if s in from_first)}

    # --- a picture ----------------------------------------------------------------------------------------------------------------
    def on_picture(self, x: float, y: float) -> tuple[int, int]:
        """#177: a point of the map as thousandths of svg()'s width and height, from its top left: what a page needs to put a dot on it."""
        xs, ys = [v[0] for v in self.vertexes], [v[1] for v in self.vertexes]
        w, h = max(xs) - min(xs) + 2 * PAD, max(ys) - min(ys) + 2 * PAD
        px, py = (x - min(xs) + PAD) / w, (max(ys) - y + PAD) / h
        return round(1000 * min(1, max(0, px))), round(1000 * min(1, max(0, py)))

    def svg(self) -> str:
        xs = [v[0] for v in self.vertexes]
        ys = [v[1] for v in self.vertexes]
        x0, y0, w, h = min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
        pad = PAD
        tr = lambda x, y: (x - x0 + pad, (y0 + h) - y + pad)  # noqa: E731   (Doom's y grows up, SVG's grows down)
        out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w + 2 * pad} {h + 2 * pad}" role="img" '
               f'aria-label="{self.name}: walls, the navigation graph, items and starts">',
               '<rect width="100%" height="100%" fill="#fff"/>']
        for ln in self.lines:
            (a, b), (c, d) = tr(*self.vertexes[ln["v1"]]), tr(*self.vertexes[ln["v2"]])
            color = "#c0392b" if ln["special"] in DOORS else ("#111" if ln["back"] is None else "#bbb")
            out.append(f'<line x1="{a}" y1="{b}" x2="{c}" y2="{d}" stroke="{color}" stroke-width="{6 if ln["back"] is None else 3}"/>')
        for u, vs in self.edges.items():
            for v in vs:
                if u < v and u in self.centres and v in self.centres:
                    (a, b), (c, d) = tr(*self.centres[u]), tr(*self.centres[v])
                    out.append(f'<line x1="{a:.0f}" y1="{b:.0f}" x2="{c:.0f}" y2="{d:.0f}" stroke="#2e86c1" stroke-width="2" stroke-dasharray="8 6"/>')
        colors = {"weapon": "#8e44ad", "ammo": "#d68910", "health": "#27ae60", "armour": "#2471a3", "powerup": "#17a589", "start": "#000"}
        for it in self.items():
            if it["kind"] in colors:
                a, b = tr(it["x"], it["y"])
                out.append(f'<circle cx="{a}" cy="{b}" r="{20 if it["kind"] == "start" else 14}" fill="{colors[it["kind"]]}">'
                           f'<title>{it["name"]}</title></circle>')
        out.append("</svg>")
        return "\n".join(out)


def point(s: str) -> tuple[int, int]:
    try:
        x, y = (int(v) for v in s.split(","))
        return x, y
    except ValueError:
        raise argparse.ArgumentTypeError("X,Y in map units") from None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["summary", "path", "svg"])
    ap.add_argument("--wad", default="/opt/wad/freedm.wad")
    ap.add_argument("--map", default="MAP15")
    ap.add_argument("--from", dest="src", type=point)
    ap.add_argument("--to", dest="dst", type=point)
    ap.add_argument("--out", default="")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        m = Map(Path(a.wad).read_bytes(), a.map)
    except (OSError, WadError, struct.error) as e:
        print(f"wadmap: {e}", file=sys.stderr)
        return 2
    if a.cmd == "summary":
        s = m.summary()
        if a.json:
            print(json.dumps(s, sort_keys=True))
        else:
            print(f"{s['map']}: {s['sectors']} sectors, {s['lines']} lines, {s['things']} things, {s['doors']} door(s), {s['graph_edges']} graph edges")
            print("  " + ", ".join(f"{k} {v}" for k, v in sorted(s["by_kind"].items())))
            print(f"  weapons: {', '.join(s['weapons']) or 'none'}")
            print(f"  deathmatch starts: {s['deathmatch_starts']}, reachable from the first: {s['starts_reachable_from_the_first']}")
        return 0
    if a.cmd == "path":
        if not a.src or not a.dst:
            print("wadmap: path --from X,Y --to X,Y", file=sys.stderr)
            return 2
        sa, sb = m.locate(*a.src), m.locate(*a.dst)
        p = m.path(sa, sb)
        out = {"from": {"point": a.src, "sector": sa}, "to": {"point": a.dst, "sector": sb}, "sectors": p,
               "waypoints": [[round(c) for c in m.centres[s]] for s in p] if p else None}
        print(json.dumps(out, sort_keys=True) if a.json else (f"no path from sector {sa} to {sb}" if p is None else
              f"{len(p)} sectors: " + " -> ".join(map(str, p))))
        return 0 if p is not None else 1
    if not a.out:
        print("wadmap: svg --out <file.svg>", file=sys.stderr)
        return 2
    Path(a.out).write_text(m.svg())
    print(f"wadmap: {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
