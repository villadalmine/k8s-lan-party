#!/usr/bin/env python3
"""A house robot's perception (#130, the robot brains ladder #128): what its own screen says, read inside the robot, without a model.

Doom's status bar is drawn with the WAD's own fonts at fixed places (320x200, the bottom 32 rows), so it can be read exactly: each digit
is matched against the font's glyphs, taken from the same WAD every player has (FreeDM's STTNUM0-9 and STTMINUS for the big red numbers,
STYSNUM0-9 for the small yellow ammo counters; colours from its PLAYPAL). A frame gives one `Perception`:

- ammo (of the weapon in hand), health, armour, frags (negative after a suicide: Doom draws a minus);
- the four ammo counters and their maximums (bullets, shells, rockets, cells), so the weapon in hand is known when its ammo is unique;
- the view's red tint (Doom flashes red on damage and fills the screen red on death).

From two Perceptions in a row come the events: hit (health down), pickup (health, armour or an ammo counter up), frag (frags up),
self-kill (frags down: a rocket at a wall next to it), died (health to 0), respawned. The next rungs of the ladder (#132 tactics) decide
on these. Fair by construction: only what the player's own screen shows, never the server's truth.

    perception.py frame --wad /opt/wad/freedm.wad --display :99     one frame of this pod's screen, as JSON
    perception.py file FRAME.rgb[.gz] --font FONT.json              a recorded 320x200 rgb24 frame
    perception.py font --wad freedm.wad --out FONT.json             the glyphs this module needs, extracted from a WAD

Free software only (Python's standard library; ffmpeg for `frame`). CPU only: a frame is read in a few milliseconds.
"""
import argparse
import gzip
import json
import struct
import subprocess
import sys
import time

W, H = 320, 200
FRAME = W * H * 3
BIG = 13                  # a big digit's advance (STTNUM's width): numbers are drawn right-aligned from these right edges, y 171
FIELDS = {"ammo": 44, "health": 90, "frags": 138, "armour": 221}
BIG_Y = 171
SMALL = 4                 # a small digit's advance (STYSNUM); the counters at x 288 (now) and 314 (maximum)
COUNTERS = {"bullets": 173, "shells": 179, "rockets": 185, "cells": 191}
NOW_X, MAX_X = 288, 314
BIG_MAX_ERR = 11.0        # mean colour error (0-255) under which a glyph is read: measured 6.6-7.8 right, 12+ wrong, on real frames
SMALL_MAX_ERR = 25.0
VIEW_H = 168
DEAD_RED = 60.0           # brain.py's: the whole view this red is the death screen
GLYPHS = [f"STTNUM{i}" for i in range(10)] + ["STTMINUS"] + [f"STYSNUM{i}" for i in range(10)]
AMMO_OF = {"bullets": "pistol or chaingun", "shells": "shotgun", "rockets": "rocket launcher", "cells": "plasma or BFG"}


class FontError(Exception):
    pass


class Font:
    """The glyphs, each as (width, height, left offset, top offset, [(x, y, r, g, b)...]) of its drawn pixels."""

    def __init__(self, glyphs: dict):
        missing = [g for g in GLYPHS if g not in glyphs]
        if missing:
            raise FontError(f"the font lacks {', '.join(missing)}")
        self.glyphs = glyphs

    @classmethod
    def from_wad(cls, path: str) -> "Font":
        try:
            with open(path, "rb") as f:
                d = f.read()
            magic, n, off = struct.unpack_from("<4sii", d)
            if magic not in (b"IWAD", b"PWAD") or n < 0 or off < 12 or off + 16 * n > len(d):
                raise FontError(f"{path}: not a WAD")
            lumps = {}
            for i in range(n):
                p, sz, nm = struct.unpack_from("<ii8s", d, off + 16 * i)
                lumps[nm.rstrip(b"\0").decode("latin-1")] = (p, sz)   # the last of a name wins, as in Doom
            if "PLAYPAL" not in lumps:
                raise FontError(f"{path}: no PLAYPAL")
            pp = lumps["PLAYPAL"][0]
            pal = d[pp:pp + 768]
            glyphs = {}
            for name in GLYPHS:
                if name not in lumps:
                    raise FontError(f"{path}: no {name}")
                glyphs[name] = _patch(d, lumps[name], pal)
        except (OSError, struct.error, IndexError) as e:
            raise FontError(f"{path}: {e}") from None
        return cls(glyphs)

    @classmethod
    def from_json(cls, path: str) -> "Font":
        try:
            with open(path) as f:
                raw = json.load(f)["glyphs"]
            return cls({k: (v[0], v[1], v[2], v[3], [tuple(p) for p in v[4]]) for k, v in raw.items()})
        except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
            raise FontError(f"{path}: {e}") from None

    def to_json(self) -> dict:
        return {"source": "FreeDM (Freedoom), BSD-3-Clause: the status bar fonts STTNUM, STTMINUS, STYSNUM with PLAYPAL's colours",
                "glyphs": {k: [v[0], v[1], v[2], v[3], [list(p) for p in v[4]]] for k, v in self.glyphs.items()}}


def _patch(d: bytes, lump: tuple, pal: bytes) -> tuple:
    """Doom's picture format: a header, one offset per column, each column a list of posts (top, length, pixels), 255 ends it."""
    p, size = lump
    w, h, lo, to = struct.unpack_from("<hhhh", d, p)
    if not (0 < w <= 64 and 0 < h <= 64):
        raise FontError("a font glyph of an odd size")
    px = []
    for x in range(w):
        c = p + struct.unpack_from("<I", d, p + 8 + 4 * x)[0]
        guard = 0
        while d[c] != 255 and guard < 64:
            top, ln = d[c], d[c + 1]
            for k in range(ln):
                ci = d[c + 3 + k]
                px.append((x, top + k, pal[ci * 3], pal[ci * 3 + 1], pal[ci * 3 + 2]))
            c += ln + 4
            guard += 1
        if c > p + size:
            raise FontError("a font glyph runs past its lump")
    return (w, h, lo, to, px)


def _err(frame: bytes, glyph: tuple, x: int, y: int) -> float:
    w, h, lo, to, px = glyph
    ox, oy = x - lo, y - to
    if ox < 0 or oy < 0 or ox + w > W or oy + h > H or not px:
        return 1e9
    e = 0
    for gx, gy, r, g, b in px:
        i = ((oy + gy) * W + ox + gx) * 3
        e += abs(frame[i] - r) + abs(frame[i + 1] - g) + abs(frame[i + 2] - b)
    return e / (3 * len(px))


def _err_tinted(frame: bytes, glyph: tuple, x: int, y: int) -> float:
    """The error once a screen flash is taken out. Odamex blends the whole screen, status bar included, toward red (damage) or gold
    (a pickup): each channel becomes c * s + o. Per channel, s and o are fitted (least squares) between the glyph's colours and the
    frame's, s kept within 0.5-1.2 (a flash dims, it never flattens a digit into its background), and the rest is the error."""
    w, h, lo, to, px = glyph
    ox, oy = x - lo, y - to
    if ox < 0 or oy < 0 or ox + w > W or oy + h > H or len(px) < 4:
        return 1e9
    total = 0.0
    for c in range(3):
        gs = [g[2 + c] for g in px]
        fs = [frame[((oy + g[1]) * W + ox + g[0]) * 3 + c] for g in px]
        n = len(gs)
        mg, mf = sum(gs) / n, sum(fs) / n
        var = sum((a - mg) ** 2 for a in gs)
        sl = (sum((a - mg) * (b - mf) for a, b in zip(gs, fs)) / var) if var else 1.0
        sl = min(1.2, max(0.5, sl))
        off = mf - sl * mg
        total += sum(abs(b - (sl * a + off)) for a, b in zip(gs, fs))
    return total / (3 * len(px))


def number(frame: bytes, font: Font, right: int, y: int, prefix: str, advance: int, digits: int, max_err: float,
           minus: bool = False) -> int | None:
    """A right-aligned number: digits read from the right while one matches; None when not even one does (no number drawn there).
    A digit that matches no glyph exactly is matched again with the screen's flash taken out (_err_tinted)."""
    val, n = 0, 0
    for k in range(1, digits + 1):
        x = right - advance * k
        best, d = min((_err(frame, font.glyphs[f"{prefix}{i}"], x, y), i) for i in range(10))
        if best > max_err:
            best, d = min((_err_tinted(frame, font.glyphs[f"{prefix}{i}"], x, y), i) for i in range(10))
        if best > max_err:
            break
        val += d * 10 ** n
        n += 1
    if n == 0:
        return None
    if minus:   # Doom: the minus is drawn 8 to the left of the leftmost digit (its own left offset applies)
        x = right - advance * n - 8
        g = font.glyphs["STTMINUS"]
        if _err(frame, g, x, y) <= max_err or _err_tinted(frame, g, x, y) <= max_err:
            val = -val
    return val


def red(frame: bytes) -> float:
    """How red the view is (a wound, a death). Magenta is a player drawn so by client.sh (brain.py: marked), close by, not blood."""
    s = n = 0
    for y in range(0, VIEW_H, 8):
        row = y * W
        for x in range(0, W, 8):
            i = (row + x) * 3
            r, g, b = frame[i], frame[i + 1], frame[i + 2]
            if r >= 60 and b >= 60 and r > g + 45 and b > g + 45:
                continue
            s += r - g
            n += 1
    return s / max(1, n)


def perceive(frame: bytes, font: Font) -> dict:
    """One frame's Perception: a dict of plain values (JSON-ready); a field the screen does not show is None."""
    if len(frame) < FRAME:
        raise ValueError(f"a frame is {FRAME} bytes of rgb24 at {W}x{H}")
    p: dict = {}
    for name, right in FIELDS.items():
        p[name] = number(frame, font, right, BIG_Y, "STTNUM", BIG, 3, BIG_MAX_ERR, minus=(name == "frags"))
    for name, y in COUNTERS.items():
        p[name] = number(frame, font, NOW_X, y, "STYSNUM", SMALL, 3, SMALL_MAX_ERR)
        p[f"{name}_max"] = number(frame, font, MAX_X, y, "STYSNUM", SMALL, 3, SMALL_MAX_ERR)
    same = [k for k in COUNTERS if p["ammo"] is not None and p[k] == p["ammo"]]
    p["weapon"] = AMMO_OF[same[0]] if len(same) == 1 else ("fist or chainsaw" if p["ammo"] is None and p["health"] is not None else None)
    p["red"] = round(red(frame), 1)
    p["dead"] = p["health"] == 0 or p["red"] >= DEAD_RED
    p["statusbar"] = p["health"] is not None   # False: no status bar on screen (the automap, a menu, the death scoreboard)
    return p


def events(prev: dict | None, cur: dict) -> list[str]:
    """What happened between two Perceptions in a row. Only fields both frames show are compared."""
    if not prev:
        return []
    out = []
    def both(k):
        return prev.get(k) is not None and cur.get(k) is not None
    if not prev.get("dead") and cur.get("dead"):
        out.append("died")
    if prev.get("dead") and not cur.get("dead") and cur.get("statusbar"):
        out.append("respawned")
    if both("health") and cur["health"] < prev["health"] and not cur.get("dead") and not prev.get("dead"):
        out.append("hit")
    if both("frags") and cur["frags"] > prev["frags"]:
        out.append("frag")
    if both("frags") and cur["frags"] < prev["frags"]:
        out.append("self-kill")   # in deathmatch only a suicide takes a frag away (a rocket at a wall next to it, a fall)
    up = [k for k in ("health", "armour", *COUNTERS) if both(k) and cur[k] > prev[k]]
    if up and "respawned" not in out and not cur.get("dead"):   # dead, nothing is picked up
        out.append("pickup")
    return out


def load(path: str) -> bytes:
    with open(path, "rb") as f:
        data = f.read()
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def grab(display: str) -> bytes:
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-draw_mouse", "0", "-f", "x11grab", "-video_size", f"{W}x{H}", "-i", display,
                        "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=20, check=False)
    if len(r.stdout) < FRAME:
        raise SystemExit(f"perception: no frame from {display}: {r.stderr.decode(errors='replace').strip()[:200]}")
    return r.stdout[:FRAME]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["frame", "file", "font"])
    ap.add_argument("path", nargs="?")
    ap.add_argument("--wad", default="/opt/wad/freedm.wad")
    ap.add_argument("--font")
    ap.add_argument("--display", default=":99")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    try:
        font = Font.from_json(a.font) if a.font else Font.from_wad(a.wad)
    except FontError as e:
        print(f"perception: {e}", file=sys.stderr)
        return 2
    if a.cmd == "font":
        text = json.dumps(font.to_json(), separators=(",", ":")) + "\n"
        if a.out:
            with open(a.out, "w") as f:
                f.write(text)
        else:
            sys.stdout.write(text)
        return 0
    frame = grab(a.display) if a.cmd == "frame" else load(a.path or "")
    t0 = time.process_time()
    p = perceive(frame, font)
    p["cpu_ms"] = round((time.process_time() - t0) * 1000, 1)
    print(json.dumps(p, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
