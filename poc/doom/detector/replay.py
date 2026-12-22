#!/usr/bin/env python3
"""Inside a container of the Doom image: one demo played twice, tic by tic, with the game's WAD and with the painted one (labels.py), and
written as pairs of pictures of the same moment (#134).

  replay.py <demo.odd> <wads dir> <out file> [tics between pictures]

The two plays pause at different tics, so the second one moves on until its walls are the first one's (the walls of both WADs are the same
picture); from there on both move tic by tic, together. A flash (a wound, a pickup, a shot) changes the walls' light in one of them only: what
lies between two pictures that do match is paired too, as a tic lost in between would show in the second. The rest is left out, never guessed.
The file: per pair, two zlib blocks (a length, then the block): the view
in RGB, and the painted view, a byte a pixel: 0 nothing, k + 1 for the kind k."""
from __future__ import annotations

import os
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from labels import COLOUR, grey, readdressed  # noqa: E402

W, H = 320, 168   # the view, without the status bar
TIC = 0.045       # s for a tic to be played and drawn: Doom's is 0.029
SAME = 0.03       # of the walls' samples may differ in two pictures of one moment (things drawn over them)
LONG = 40         # pictures without a match before the two plays count as apart
SPOTS = [(y * W + x) * 3 for y in range(36, 134, 6) for x in range(4, W, 8)]
# the players' colours, one a demo: the detector learns a shape, not a colour (a person plays in any)
COLOURS = ("", "ff 00 ff", "40 cf 00", "60 60 60", "80 50 20", "d0 20 20", "20 40 d0", "e0 e0 e0")
LOG = Path("/tmp/.odamex/odamex.log")


class Play:
    def __init__(self, demo: Path, wad: Path, n: int, colour: str = "", feed: bool = True):
        # feed: the text over the picture. The painted play has none, for it would count as a thing; and no red or gold flash: its palettes are all one
        LOG.unlink(missing_ok=True)
        fb = Path(f"/tmp/fb{n}")
        fb.mkdir(exist_ok=True)
        self.env = dict(os.environ, DISPLAY=f":{70 + n}", SDL_AUDIODRIVER="dummy", HOME="/tmp")
        quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        self.x = subprocess.Popen(["Xvfb", f":{70 + n}", "-screen", "0", f"{W}x200x24", "-fbdir", str(fb), "-nocursor"], **quiet)
        self.file = fb / "Xvfb_screen0"
        time.sleep(1)
        self.game = subprocess.Popen(["./odamex", "-iwad", str(wad), "-waddir", str(wad.parent), "-width", str(W), "-height", "200", "+vid_maxfps", "35",
                                      "+show_messages", "0", "+hud_demobar", "0", "+hud_feedobits", "1" if feed else "0", "+hud_targetnames", "1" if feed else "0",
                                      "+r_forceenemycolor", "1" if colour else "0", "+r_enemycolor", colour or "40 cf 00", "+netplay", str(demo)], cwd="/opt/odamex", env=self.env, **quiet)
        end = time.monotonic() + 40
        while "joined the game" not in self.log():
            if time.monotonic() > end or self.game.poll() is not None:
                raise RuntimeError("the demo does not play: " + self.log()[-300:])
            time.sleep(0.05)
        for _ in range(5):   # a key pressed while it still loads is lost
            self.key("space")
            end = time.monotonic() + 2
            while time.monotonic() < end:
                if "Demo paused" in self.log():
                    return
                time.sleep(0.05)
        raise RuntimeError("the demo does not pause")

    def log(self) -> str:
        return LOG.read_text(errors="replace") if LOG.exists() else ""

    def key(self, k: str) -> None:
        subprocess.run(["xdotool", "key", k], env=self.env, check=False)

    def on(self, tics: int) -> bool:
        for _ in range(tics):
            self.key("Right")
            time.sleep(TIC)
        return self.game.poll() is None and self.log().count("Demo paused") >= 1 and "Demo has ended" not in self.log()

    def view(self) -> bytes:
        d = self.file.read_bytes()
        h = struct.unpack_from(">25I", d)
        o, line = h[0] + 12 * h[19], h[12]
        r = d[o:o + line * H]
        out = bytearray(W * H * 3)
        out[0::3], out[1::3], out[2::3] = r[2::4], r[1::4], r[0::4]
        return bytes(out)

    def stop(self) -> None:
        for p in (self.game, self.x):
            p.kill()
            p.wait()


def walls(real: bytes) -> list:
    return [grey(real[i], real[i + 1], real[i + 2]) for i in SPOTS]


def apart(known: list, painted: bytes) -> float:
    """The part of the walls' samples that differ (where the painted picture has a thing, nothing is compared)."""
    pairs = [(k, painted[i]) for k, i in zip(known, SPOTS) if painted[i] == painted[i + 1] == painted[i + 2]]
    return sum(abs(a - b) > 2 for a, b in pairs) / max(1, len(pairs))


def kinds(painted: bytes) -> bytes:
    """A byte a pixel: 0, or 1 + the kind whose colour it is."""
    out = bytearray(W * H)
    r, g, b = painted[0::3], painted[1::3], painted[2::3]
    for k, c in enumerate(COLOUR):
        masks = [ch.translate(bytes(1 if v == want else 0 for v in range(256))) for ch, want in zip((r, g, b), c)]
        hit = int.from_bytes(masks[0], "big") & int.from_bytes(masks[1], "big") & int.from_bytes(masks[2], "big")
        for i, v in enumerate(hit.to_bytes(W * H, "big")) if hit else ():
            if v:
                out[i] = k + 1
    return bytes(out)


def main(argv: list[str]) -> int:
    demo, wads, out, every = Path(argv[0]), Path(argv[1]), Path(argv[2]), int(argv[3]) if len(argv) > 3 else 7
    old = Path("/opt/wad/freedm.wad").read_bytes()
    plays = {}
    for name in ("real", "lab"):
        plays[name] = Path(f"/tmp/{name}.odd")
        plays[name].write_bytes(readdressed(demo.read_bytes(), old, (wads / name / "freedm.wad").read_bytes()))
    real, p, last = [], Play(plays["real"], wads / "real/freedm.wad", 0, COLOURS[zlib.crc32(str(demo).encode()) % len(COLOURS)]), None
    still = 0
    while still < 30 and p.on(every):   # the demo's end: the same picture for 6 s of game (the dead lie still for 3)
        v = p.view()
        still = still + 1 if v == last else 0
        last = v
        real.append(zlib.compress(v, 6))
    p.stop()
    p = Play(plays["lab"], wads / "lab/freedm.wad", 1, feed=False)
    known = [walls(zlib.decompress(z)) for z in real]
    at, moved, pairs, lost = None, 0, 0, 0
    with out.open("wb") as f:
        # find the moment: single tics, until this picture is one of the first play's and not also its neighbour's
        while at is None and moved < 40 * every and p.on(1):
            moved += 1
            v = p.view()
            near = sorted((apart(known[k], v), k) for k in range(min(len(known), moved // every + 30)))[:2]
            if near[0][0] < SAME and near[1][0] > 4 * SAME:
                at = near[0][1]
        waiting = []
        while at is not None and at < len(real):
            v = p.view()
            waiting.append((real[at], zlib.compress(kinds(v), 6)))
            if apart(known[at], v) < SAME:
                for z in (z for two in waiting for z in two):
                    f.write(struct.pack("<I", len(z)) + z)
                pairs, waiting = pairs + len(waiting), []
            elif len(waiting) >= LONG:   # no match for so long is no flash: look for the moment again
                lost, waiting, back = lost + len(waiting), [], at
                at = None
                for _ in range(4 * every):
                    v = p.view()
                    gap, k = min((apart(known[k], v), k) for k in range(back, min(len(known), back + 6)))
                    if gap < SAME:
                        at = k
                        break
                    if not p.on(1):
                        break
                if at is None:   # the painted play went on by 4 pictures while it looked
                    at = back + 4
            at += 1
            if not p.on(every):
                break
        lost += len(waiting)
    p.stop()
    print(f"{demo.name}: {len(real)} pictures, {pairs} pairs, {lost} without one, the first after {moved} tics")
    return 0 if pairs else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
