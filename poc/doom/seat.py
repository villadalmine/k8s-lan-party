#!/usr/bin/env python3
"""The seat of an agent (#210): orders for the robot's reflexes, and what the player sees told in words. Used by brain.py with --seat.

An agent (Claude Code, Hermes, any MCP client: poc/seat_mcp.py) answers in a second or more; the game moves 35 times a second. So the agent
says what (`go`, `hunt`, `hold`, `retreat`) and the tactical brain does the how. The order is a file, /tmp/order, one JSON object:

    {"do": "go", "to": "medikit-2", "seconds": 15}

It lasts `seconds` (2 to 30), or until it is done; then, or with a bad order, the brain plays on as always. What the player knows goes to
/tmp/seat.json twice a second: only what its own screen, the map everybody has and its own memory say, never where a foe hides. Each kill
leaves a picture of its own screen in /tmp/shots; `seat.py now` writes one of this moment on stdout."""
from __future__ import annotations

import json
import math
import os
import struct
import sys
import time
import zlib
from pathlib import Path

DO = ("go", "hunt", "hold", "retreat")
SHORT, LONG = 2, 30      # s: an order's life
KEEP = 20                # events remembered
SHOTS = 8                # pictures of kills kept
MANUAL = "/tmp/manual"   # fresh while a person plays: the brain presses nothing at all
LEASE = "/tmp/lease.json"   # #227: explicit control lease (agent | human), enforced outside any LLM
CONTROLLERS = ("agent", "human")
KEYS = {"forward": "Up", "back": "Down", "left": "Left", "right": "Right", "side-left": "a", "side-right": "d", "fire": "Control_L", "use": "space",
        "run": "Shift_L", **{f"weapon-{n}": str(n) for n in range(1, 8)}}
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


def png(frame: bytes, w: int = 320, h: int = 200, times: int = 2) -> bytes:
    """The screen (raw RGB) as a PNG, `times` larger for the eyes of a person or a model."""
    rows = []
    for y in range(h):
        row = frame[y * w * 3:(y + 1) * w * 3]
        big = bytearray(len(row) * times)
        for c in range(3):
            for t in range(times):
                big[c + 3 * t::3 * times] = row[c::3]
        rows += [b"\0" + bytes(big)] * times
    part = lambda kind, d: struct.pack(">I", len(d)) + kind + d + struct.pack(">I", zlib.crc32(kind + d))  # noqa: E731
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", w * times, h * times, 8, 2, 0, 0, 0))
            + part(b"IDAT", zlib.compress(b"".join(rows), 6)) + part(b"IEND", b""))


def read_lease(path: str = LEASE) -> dict:
    """Who holds the control lease now (#227): 'agent' by default, or 'human' while a person drives."""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(d, dict) and d.get("controller") in CONTROLLERS:
            return {"controller": d["controller"], "epoch": int(d.get("epoch", 0)), "at": float(d.get("at", 0.0))}
    except (OSError, ValueError, TypeError):
        pass
    return {"controller": "agent", "epoch": 0, "at": 0.0}


def set_lease(controller: str, path: str = LEASE, clock=time.time) -> dict:
    """Atomically set the control lease (#227); bumps epoch on every handover."""
    if controller not in CONTROLLERS:
        raise ValueError("controller is agent or human")
    old = read_lease(path)
    changed = old["controller"] != controller
    epoch = int(old.get("epoch", 0)) + (1 if changed else 0)
    at = round(clock(), 3) if changed or not old.get("at") else float(old["at"])
    out = {"controller": controller, "epoch": epoch, "at": at}
    with open(path + ".new", "w", encoding="utf-8") as f:
        json.dump(out, f)
    os.replace(path + ".new", path)
    return out


def by_hand(path: str = MANUAL, lease_path: str = LEASE) -> bool:
    """A person plays now: either they hold the explicit control lease (#227) or their key stream touched /tmp/manual."""
    if read_lease(lease_path)["controller"] == "human":
        return True
    try:
        return time.time() - os.stat(path).st_mtime < 2
    except OSError:
        return False


def hand(lines, run, path: str = MANUAL, clock=time.monotonic) -> None:
    """A person's keys (#210): `lines` gives a JSON list of the keys held, or None when a quarter of a second went by without one; run(argv) is
    xdotool. Keys nobody repeats for 1.5 s are let go of. When the lines end everything is let go of and the brain plays on."""
    held, heard = set(), clock()
    def to(new: set) -> set:
        args = [a for k in sorted(held - new) for a in ("keyup", KEYS[k])] + [a for k in sorted(new - held) for a in ("keydown", KEYS[k])]
        if args:
            run(["xdotool", *args])
        return new
    Path(path).touch()
    time.sleep(0.3)           # a look of the brain: it lets go of its own keys first
    try:
        for line in lines:
            Path(path).touch()
            if line is None:
                if held and clock() - heard > 1.5:
                    held = to(set())
                continue
            try:
                want = json.loads(line)
            except ValueError:
                continue
            if isinstance(want, list):
                heard, held = clock(), to({k for k in want if isinstance(k, str) and k in KEYS})
    finally:
        to(set())
        Path(path).unlink(missing_ok=True)


class Seat:
    def __init__(self, guide, order_file: str = "/tmp/order", say_file: str = "/tmp/seat.json", clock=time.time,
                 shots: str = "/tmp/shots", manual_file: str = MANUAL, lease_file: str = LEASE):
        self.shots, self.recent, self.pictures, self.kills, self.counts = shots, [], [], 0, []
        self.guide, self.order_file, self.say_file, self.clock = guide, order_file, say_file, clock
        self.manual_file, self.lease_file = manual_file, lease_file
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
        lease = read_lease(self.lease_file)
        try:
            st = os.stat(self.order_file)
            stamp = st.st_mtime_ns, st.st_ino
        except OSError:
            stamp = None
        if lease["controller"] == "human":
            self.drop("human")
            if stamp is not None and stamp != self.stamp:
                self.stamp = stamp   # consume late order so it never replays after handover
                self.last = {"do": None, "ended": "refused: human holds the lease"}
            return None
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

    def look(self, frame: bytes | None, foes: int) -> None:
        """The last two seconds of its screen, for the picture of a kill: the status bar tells of it up to a second later."""
        if frame is not None:
            self.recent = (self.recent + [(frame, foes)])[-10:]

    def snap(self, now: float) -> None:
        if not self.recent:
            return
        frame = next((f for f, n in reversed(self.recent) if n), self.recent[len(self.recent) // 2][0])   # the last with the foe in it
        self.kills += 1
        name = f"frag-{self.kills}"
        try:
            os.makedirs(self.shots, exist_ok=True)
            with open(f"{self.shots}/{name}.png", "wb") as f:
                f.write(png(frame))
            self.pictures.append((now, name))
            for _, old in self.pictures[:-SHOTS]:
                os.unlink(f"{self.shots}/{old}.png")
        except OSError:
            pass
        self.pictures = self.pictures[-SHOTS:]

    def hear(self, events: list, frags: int | None = None) -> None:
        """`frags`: the count now. One misread for a moment and read well again looks like a kill: it is not above what it was seconds ago."""
        now = self.clock()
        before = [n for t, n in self.counts if now - t < 4]
        if "frag" in events and (frags is None or not before or frags > max(before)):
            self.snap(now)
        if frags is not None:
            self.counts = [(t, n) for t, n in self.counts if now - t < 4] + [(now, frags)]
        self.events = (self.events + [(now, e) for e in events])[-KEEP:]

    def tell(self, brain, at: tuple | None, seen: dict | None, foes: int, force: bool = False) -> dict | None:
        """What the player knows, for the agent; at most every half second."""
        now = self.clock()
        if now - self.told < 0.5 and not force:
            return None
        self.told = now
        s = seen or {}
        lease = read_lease(self.lease_file)
        out = {"at": round(now, 1), "health": s.get("health"), "armour": s.get("armour"), "ammo": s.get("ammo"), "weapon": s.get("weapon"),
               "frags": s.get("frags"), "dead": bool(s.get("dead")), "doing": brain.state, "controller": lease["controller"],
               "lease_epoch": lease["epoch"], "person_plays": by_hand(self.manual_file, self.lease_file), "foe_in_sight": foes > 0,
               "foe_last_seen_s": round((brain.tick - brain.seen_at) / brain.fps, 1) if 0 <= brain.seen_at and brain.tick - brain.seen_at < 60 * brain.fps else None,
               "order": dict(self.order, left=round(self.until - now, 1)) if self.order else None, "last_order": self.last,
               "pictures": [{"id": n, "ago": round(now - t, 1)} for t, n in self.pictures],
               "events": [{"ago": round(now - t, 1), "what": e} for t, e in self.events if now - t < 30],
               "here": [round(x) for x in at] if at is not None else None, "places": []}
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


if __name__ == "__main__":
    if sys.argv[1:2] == ["lease"]:
        who = (sys.argv[2:3] or ["status"])[0]
        lp = os.environ.get("SEAT_LEASE", LEASE)
        if len(sys.argv) > 3 or who not in ("human", "agent", "status"):
            sys.exit("seat.py lease [human|agent|status]")
        print(json.dumps(read_lease(lp) if who == "status" else set_lease(who, lp)))
        sys.exit(0)
    import brain
    import select
    if sys.argv[1:] == ["keys"]:
        import subprocess
        env = {"DISPLAY": ":" + os.environ.get("DISPLAY_NUM", "99"), "PATH": os.environ.get("PATH", "/usr/bin:/bin")}

        def lines():
            left = b""
            while True:
                if not select.select([0], [], [], 0.25)[0]:
                    yield None
                    continue
                got = os.read(0, 65536)
                if not got:
                    return
                *whole, left = (left + got).split(b"\n")
                yield from whole[-20:]
                left = left[-4096:]
        hand(lines(), lambda argv: subprocess.run(argv, env=env, check=False))
        sys.exit(0)
    if sys.argv[1:] not in (["now"], ["stream"]):
        sys.exit("seat.py now       a PNG of the player's screen on stdout\nseat.py stream    up to 25 a second, each after its length (4 bytes), until stdin ends\n"
                 "seat.py keys      a person plays: the keys held, a JSON list a line on stdin, until it ends\n"
                 "seat.py lease     who holds the controls: human, agent or status")
    screen = brain.Screen(os.environ.get("OUT", "/tmp/doom") + "/fb/Xvfb_screen0")
    if sys.argv[1] == "now":
        sys.stdout.buffer.write(png(screen.frame()))
        sys.exit(0)
    while not select.select([sys.stdin], [], [], 1 / 25)[0]:   # whoever watches went away: stdin ends, and so does this
        shot = png(screen.frame(), times=1)
        sys.stdout.buffer.write(struct.pack(">I", len(shot)) + shot)
        sys.stdout.buffer.flush()
