#!/usr/bin/env python3
"""The seat of an agent (#210): orders for the robot's reflexes, and what the player sees told in words. Used by brain.py with --seat.

An agent (Claude Code, Hermes, any MCP client: poc/seat_mcp.py) answers in a second or more; the game moves 35 times a second. So the agent
says what (`go`, `hunt`, `hold`, `retreat`) and the tactical brain does the how. The order is a file, /tmp/order, one JSON object:

    {"do": "go", "to": "medikit-2", "seconds": 15}

It lasts `seconds` (2 to 30), or until it is done; then, or with a bad order, the brain plays on as always. What the player knows goes to
/tmp/seat.json twice a second: only what its own screen, the map everybody has and its own memory say, never where a foe hides."""
from __future__ import annotations

import json
import math
import os
import time

DO = ("go", "hunt", "hold", "retreat")
SHORT, LONG = 2, 30      # s: an order's life
KEEP = 20                # events remembered
SIDE = ("ahead", "ahead left", "left", "behind left", "behind", "behind right", "right", "ahead right")


def parse(text: str, places: dict) -> dict:
    """The order, or ValueError saying what is wrong with it."""
    try:
        o = json.loads(text)
    except ValueError:
        raise ValueError("not JSON") from None
    if not isinstance(o, dict) or set(o) - {"do", "to", "seconds"}:
        raise ValueError("an order has do, to and seconds")
    if o.get("do") not in DO:
        raise ValueError(f"do is one of {', '.join(DO)}")
    secs = o.get("seconds", 10)
    if isinstance(secs, bool) or not isinstance(secs, (int, float)) or not SHORT <= secs <= LONG:
        raise ValueError(f"seconds is {SHORT} to {LONG}")
    if o["do"] == "go" and (not isinstance(o.get("to"), str) or o["to"] not in places):
        raise ValueError("go needs `to`, the id of a place")
    return {"do": o["do"], "to": o["to"] if o["do"] == "go" else None, "seconds": float(secs)}


def names(things: list) -> dict:
    """An id for each place, the same in every match: medikit-1, medikit-2, ... in the map's own order."""
    n, out = {}, {}
    for k, it in enumerate(things):
        base = it["name"].replace(" ", "-")
        n[base] = n.get(base, 0) + 1
        out[f"{base}-{n[base]}"] = k
    return out


class Seat:
    def __init__(self, guide, order_file: str = "/tmp/order", say_file: str = "/tmp/seat.json", clock=time.time):
        self.guide, self.order_file, self.say_file, self.clock = guide, order_file, say_file, clock
        self.places = names(guide.items)
        self.ids = {k: i for i, k in self.places.items()}
        self.order, self.until, self.stamp, self.last = None, 0.0, None, None
        self.events, self.told, self.read_at = [], -1e9, None

    def drop(self, how: str) -> None:
        if self.order is not None:
            self.last = dict(self.order, ended=how)
            self.order = self.guide.order = None
            self.guide.goal, self.guide.points = None, []

    def step(self, at: tuple | None, seen: dict | None) -> dict | None:
        """Every look: a new order in, a finished one out. Returns the order in force."""
        now = self.clock()
        try:
            st = os.stat(self.order_file)
            stamp = st.st_mtime_ns, st.st_ino
        except OSError:
            stamp = None
        if stamp is not None and stamp != self.stamp:
            self.stamp = stamp
            try:
                with open(self.order_file, encoding="utf-8", errors="replace") as f:
                    new = parse(f.read(1024), self.places)
            except (ValueError, OSError) as e:
                self.last = {"do": None, "ended": f"refused: {e}"}   # the order before goes on
            else:
                self.drop("replaced")
                if now - st.st_mtime < new["seconds"]:   # one left there by an old session is not obeyed
                    self.order, self.until = new, st.st_mtime + new["seconds"]
                    k = self.places.get(new["to"]) if new["to"] else None
                    self.guide.order = (new["do"], k)
                    self.guide.goal, self.guide.points = None, []
                    if k is not None:
                        self.guide.left.pop(k, None)   # told to go: whether or not it was there a moment ago
        if self.order is not None:
            k = self.places.get(self.order["to"]) if self.order["to"] else None
            if now >= self.until:
                self.drop("time")
            elif seen and seen.get("dead"):
                self.drop("died")
            elif k is not None and at is not None and self.guide.on(k, at[0], at[1]):
                self.drop("reached")
        return self.order

    def hear(self, events: list) -> None:
        now = self.clock()
        self.events = (self.events + [(now, e) for e in events])[-KEEP:]

    def tell(self, brain, at: tuple | None, seen: dict | None, foes: int, force: bool = False) -> dict | None:
        """What the player knows, for the agent; at most every half second."""
        now = self.clock()
        if now - self.told < 0.5 and not force:
            return None
        self.told = now
        s = seen or {}
        out = {"at": round(now, 1), "health": s.get("health"), "armour": s.get("armour"), "ammo": s.get("ammo"), "weapon": s.get("weapon"),
               "frags": s.get("frags"), "dead": bool(s.get("dead")), "doing": brain.state, "foe_in_sight": foes > 0,
               "foe_last_seen_s": round((brain.tick - brain.seen_at) / brain.fps, 1) if 0 <= brain.seen_at and brain.tick - brain.seen_at < 60 * brain.fps else None,
               "order": dict(self.order, left=round(self.until - now, 1)) if self.order else None, "last_order": self.last,
               "events": [{"ago": round(now - t, 1), "what": e} for t, e in self.events if now - t < 30], "places": []}
        if at is not None:
            x, y, deg = at
            far, _ = self.guide.grid.costs(x, y)
            t = brain.tick / brain.fps
            for i, k in self.places.items():
                c = self.guide.grid.beside(self.guide.thing(k), far)
                if c is None:
                    continue
                px, py = self.guide.place(k)
                turn = (math.degrees(math.atan2(py - y, px - x)) - deg) % 360
                gone = t - self.guide.left.get(k, -1e9)
                out["places"].append({"id": i, "walk": round(far[c]), "side": SIDE[round(turn / 45) % 8],
                                      **({"taken_s": round(gone)} if gone < 40 else {})})
            out["places"].sort(key=lambda p: p["walk"])
        try:
            with open(self.say_file + ".new", "w") as f:
                json.dump(out, f)
            os.replace(self.say_file + ".new", self.say_file)
        except OSError:
            pass
        return out
