#!/usr/bin/env python3
"""Labels for the detector (#134) with nobody marking a picture: the game draws them. A robot's client records its match (Odamex's own demo),
and the demo is played twice, paused and moved on tic by tic: once with the game's WAD, once with a copy of it in which every kind of thing
has one flat colour of its own. The second picture says, to the pixel, what is where in the first, hidden parts left out. Only for
training: a robot that plays sees its own screen and nothing of this.

  labels.py wads <freedm.wad> <dir>          <dir>/real/freedm.wad and <dir>/lab/freedm.wad
"""
from __future__ import annotations

import hashlib
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from detector import KINDS  # noqa: E402

# a kind's colour in the painted copy: all but black, for the game writes names and scores in the palette's nearest colour to a bright one
COLOUR = ((1, 0, 0), (1, 1, 0), (0, 0, 1), (0, 1, 0), (0, 1, 1))
WEAPONS = "SHOT SGN2 LAUN MGUN PLAS BFUG CSAW".split()
ITEMS = "STIM MEDI ARM1 ARM2 BON1 BON2 SOUL MEGA CLIP SHEL ROCK AMMO SBOX BROK CELL CELP BPAK PINV PSTR PINS SUIT PMAP PVIS".split()


def kind(sprite: str) -> int | None:
    """What a sprite's picture is (PLAYA1: a player, frame A), or None: a shot, blood, the gun in hand."""
    if sprite[:4] in ("PLAY", "PLYC"):   # frames A to G stand; from H on it falls and lies
        return 0 if sprite[4] < "H" else 1
    return 2 if sprite[:4] in WEAPONS else 3 if sprite[:4] in ITEMS else None


def directory(w: bytes) -> list:
    n, o = struct.unpack_from("<ii", w, 4)
    return [(w[o + 16 * i + 8:o + 16 * i + 16].rstrip(b"\0").decode("latin1"), *struct.unpack_from("<ii", w, o + 16 * i)) for i in range(n)]


def columns(w: bytes, at: int) -> list:
    return [at + struct.unpack_from("<i", w, at + 8 + 4 * c)[0] for c in range(struct.unpack_from("<h", w, at)[0])]


def pixels(w: bytes, at: int):
    """(offset, length) of every run of pixels of a picture in Doom's patch format."""
    for p in sorted(set(columns(w, at))):
        while w[p] != 255:
            yield p + 3, w[p + 1]
            p += w[p + 1] + 4


def quiet(w: bytes) -> bytes:
    """The same WAD without the sign PAUSE: a demo moves on tic by tic only while paused."""
    b = bytearray(w)
    for p in columns(w, next(o for n, o, _ in directory(w) if n == "M_PAUSE")):
        b[p] = 255
    return bytes(b)


def painted(w: bytes) -> bytes:
    """The copy with a colour a kind: the same size, the same lumps, the same places on the map."""
    b, lumps = bytearray(w), directory(w)
    names, at = [n for n, _, _ in lumps], {n: (o, s) for n, o, s in lumps}

    def section(a, z):
        return [x for x in lumps[names.index(a) + 1:names.index(z)] if x[2] > 0]

    flats, walls = [x for x in section("F_START", "F_END") if x[2] == 4096], section("P_START", "P_END")
    use = [0] * 256
    for _, o, s in flats:
        for v in w[o:o + s]:
            use[v] += 1
    for _, o, _ in walls:
        for p, n in pixels(w, o):
            for v in w[p:p + n]:
                use[v] += 1
    mine = sorted((i for i in range(1, 255) if not 112 <= i <= 127), key=lambda i: use[i])[:len(KINDS)]   # 112-127: a player's own colour
    black = next(i for i in range(256) if i not in mine)
    swap = bytes(black if i in mine else i for i in range(256))
    for _, o, s in flats:
        b[o:o + s] = w[o:o + s].translate(swap)
    for name, o, _ in walls:
        for p, n in pixels(w, o):
            b[p:p + n] = w[p:p + n].translate(swap)
    for name, o, _ in section("S_START", "S_END"):
        k = kind(name)
        for p, n in pixels(w, o):
            b[p:p + n] = bytes([black if k is None else mine[k]]) * n
    # the doors: the pictures that only textures named after a door are made of. Not the walls of the map: a demo brings back the textures
    # its server had, whatever the WAD says now
    t, pn, users = at["TEXTURE1"][0], at["PNAMES"][0], {}
    for k in range(struct.unpack_from("<i", w, t)[0]):
        q = t + struct.unpack_from("<i", w, t + 4 + 4 * k)[0]
        for n in range(struct.unpack_from("<h", w, q + 20)[0]):
            i = struct.unpack_from("<h", w, q + 26 + 10 * n)[0]
            users.setdefault(w[pn + 4 + 8 * i:pn + 12 + 8 * i].rstrip(b"\0").decode().upper(), []).append(b"DOOR" in w[q:q + 8])
    for name, o, _ in walls:
        if all(users.get(name, [False])):
            for p, n in pixels(w, o):
                b[p:p + n] = bytes([mine[4]]) * n
    # the light stays as it is, so the walls match the real picture's, but for the five colours
    o, s = at["COLORMAP"]
    for m in range(s // 256):
        for i in range(256):
            v = w[o + 256 * m + i]
            b[o + 256 * m + i] = i if i in mine else black if v in mine else v
    o, s = at["PLAYPAL"]
    pal = bytearray(v for i in range(256) for v in [grey(*w[o + 3 * i:o + 3 * i + 3])] * 3)
    for k, i in enumerate(mine):
        pal[3 * i:3 * i + 3] = bytes(COLOUR[k])
    b[o:o + s] = (bytes(pal) * (s // 768))[:s]
    return bytes(b)


def grey(r: int, g: int, b: int) -> int:
    return (r * 3 + g * 6 + b) // 40


def readdressed(demo: bytes, old: bytes, new: bytes) -> bytes:
    """A demo names the WAD it was recorded with by its MD5: the same demo, for another WAD of the same shape."""
    h, n = (hashlib.md5(x).hexdigest().encode() for x in (old, new))
    return re.sub(b"(?i)" + h, lambda m: n.upper() if m.group().isupper() else n, demo)


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[0] != "wads":
        print(__doc__, file=sys.stderr)
        return 2
    w = Path(argv[1]).read_bytes()
    real = quiet(w)
    for name, data in (("real", real), ("lab", painted(real))):
        d = Path(argv[2]) / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "freedm.wad").write_bytes(data)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
