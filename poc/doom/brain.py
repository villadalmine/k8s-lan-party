#!/usr/bin/env python3
"""A house robot's brain (#121, the first rung of the robot brains ladder #128): one loop, each tick it reads a frame of the robot's own
screen (ffmpeg from its Xvfb), decides, and presses keys (xdotool). Every later level of #128 changes only `decide`.

Profiles (BRAIN, or --profile):
- `pattern`: the fixed patterns a, b, c the robots played before (spin firing, run a little), one per robot (PATTERN).
- `random`: a random key set every few ticks.
- `reflex`: it looks at its own screen and decides by rules, on a coarse grid of the 3D view (the status bar is left out):
  - it pressed forward and the picture barely changed: it is at a wall, so it turns for a moment (a random side);
  - enemy colour (a player's green) near the middle of the view: it turns toward it and fires; centred, it fires;
  - the view turned redder at once (a hit: Doom flashes red on damage): it strafes, firing;
  - otherwise it runs forward, sweeping left and right now and then.
  Item colours are not chased yet (the ladder's next rungs).

Driven (#122): while /tmp/drive holds keys newer than DRIVE_FRESH seconds (a visitor of the live page drives this robot: the host's
streamer writes them), those keys are pressed instead of the brain's; when they stop coming the brain plays again. Only the names of
DRIVE_MAP become keys: never text, never the console.

Perception (#130): with frames (`reflex`), once a second it reads its own status bar (perception.py: the WAD's own font, no model): ammo,
health, armour, frags, the ammo counters, and the events between two reads (hit, pickup, frag, self-kill, died, respawned). The latest
reading goes to /tmp/perception.json (for the host and the lab); the counts go in the summary line. The next rungs decide on it (#132).

Free software only (Odamex, FreeDM, Xvfb, ffmpeg, xdotool, Python's standard library); CPU only. The frames never leave the pod.

    brain.py --profile reflex --seconds 600 [--pattern a] [--fps 5] [--display :99]

It prints one summary line at the end: the profile, the frames read and what it did (`walls`, `aims`, `hits`). Exit 0.
"""
import argparse
import json
import os
import random
import subprocess
import sys
import time

try:   # #130: beside this file in the image (/usr/local/bin) and in the repository (poc/doom)
    import perception
except ImportError:   # pragma: no cover: an image without it plays without perception
    perception = None

W, H = 320, 200          # the robot's screen (client.sh: -width 320 -height 200)
VIEW_H = 168             # the 3D view; the status bar is the bottom 32 rows
STEP = 4                 # one pixel in 4 each way: 80 x 42 samples, cheap in plain Python
FRAME = W * H * 3        # rgb24
WEAPON = (100, 220, 96)  # x0, x1, y0: the weapon's sprite (bobbing and flashing) is not the world
BAND = (24, 140)         # rows where an enemy stands, above the floor and below the ceiling

DEAD_RED = 60.0          # the whole view this red (measured: 87 and 115 when dead, under 5 alive): the death screen
WALL_DIFF = 2.5          # mean grey change per sample under which "forward" did not move the picture
HIT_RED = 14.0           # a jump of the mean red-over-green this big from one frame to the next is a hit
TARGET_MIN = 4           # samples of enemy colour that make a target (one sample is 4 x 4 pixels)
CENTRE = 24              # a target this close (in pixels) to the middle column is centred: fire

FIRE, FWD, LEFT, RIGHT, STRAFE, USE = "ctrl", "Up", "Left", "Right", "alt", "space"   # Odamex's default binds (c_bind.cpp)
DRIVE_MAP = {"up": {FWD}, "down": {"Down"}, "left": {LEFT}, "right": {RIGHT}, "fire": {FIRE}, "use": {USE},
             "strafe-left": {STRAFE, LEFT}, "strafe-right": {STRAFE, RIGHT}}   # #122: the page's key names, and nothing else
DRIVE_FRESH = 1.5
PATTERNS = {"a": (RIGHT, 2.5, 0.8), "b": (LEFT, 2.0, 1.2), "c": (RIGHT, 1.5, 1.5)}   # turn, its seconds, then forward seconds


def enemy(r: int, g: int, b: int) -> bool:
    """A player's colour: Odamex's default marine green, bright and far from the map's greys and browns."""
    return g >= 90 and g > r + 45 and g > b + 45


def features(frame: bytes, prev: bytes | None) -> dict:
    """What `reflex` needs from a frame (and the one before): the grey change, the red tint, the enemy samples' columns."""
    diff = n = 0
    red = 0
    cols = []
    for y in range(0, VIEW_H, STEP):
        row = y * W
        for x in range(0, W, STEP):
            i = (row + x) * 3
            r, g, b = frame[i], frame[i + 1], frame[i + 2]
            red += r - g
            if BAND[0] <= y < BAND[1] and enemy(r, g, b):
                cols.append(x)
            if prev is not None and not (WEAPON[0] <= x < WEAPON[1] and y >= WEAPON[2]):
                diff += abs((r + g + b) - (prev[i] + prev[i + 1] + prev[i + 2])) / 3
                n += 1
    samples = (VIEW_H // STEP) * (W // STEP)
    return {"diff": diff / n if n else None, "red": red / samples, "cols": cols}


class Brain:
    """The decision: `decide(frame)` returns the set of keys to hold until the next frame. State is kept between ticks."""

    def __init__(self, profile: str, pattern: str = "a", fps: float = 5, rng: random.Random | None = None):
        if profile not in ("pattern", "random", "reflex"):
            raise ValueError(f"unknown profile {profile}")
        self.profile, self.fps, self.rng = profile, fps, rng or random.Random()
        self.turn, turn_s, fwd_s = PATTERNS.get(pattern, PATTERNS["c"])
        self.cycle = (max(1, round(turn_s * fps)), max(1, round(fwd_s * fps)))
        self.tick, self.prev, self.prev_red, self.keys = 0, None, None, set()
        self.mode, self.left, self.side = "", 0, LEFT
        self.count = {"walls": 0, "aims": 0, "hits": 0}

    def decide(self, frame: bytes | None) -> set:
        self.tick += 1
        if self.profile == "pattern" or (self.profile == "reflex" and frame is None):   # no frames: the old pattern
            keys = self.pattern()
        elif self.profile == "random":
            keys = self.random()
        else:
            keys = self.reflex(frame)
        self.keys = keys
        return keys

    def pattern(self) -> set:
        t = (self.tick - 1) % sum(self.cycle)
        if t == sum(self.cycle) - 1:   # fire let go once a cycle, as client.sh's keyup did (a dead pattern robot is brought back by the
                                       # server's sv_forcerespawn after 3 s: only Use respawns, and the pattern never presses it)
            return {FWD}
        return {FIRE, self.turn} if t < self.cycle[0] else {FIRE, FWD}

    def random(self) -> set:
        if (self.tick - 1) % 3 == 0:
            self.held = set(self.rng.choice([[FWD], [LEFT], [RIGHT], [FWD, FIRE], [FIRE], [STRAFE, LEFT], [STRAFE, RIGHT], [FWD, LEFT, FIRE]]))
        return set(self.held)

    def reflex(self, frame: bytes) -> set:
        f = features(frame, self.prev)
        self.prev, red0, self.prev_red = frame, self.prev_red, f["red"]
        if f["red"] >= DEAD_RED:                 # dead: press Use, the only key that respawns (Odamex 12.3.0 P_DeathThink, BT_USE),
            self.mode = ""                        # again and again (a held key is one press), before the server's own 3 s
            return set() if USE in self.keys else {USE}
        if self.mode and self.left > 0:          # finishing a turn or a strafe
            self.left -= 1
            return {self.side, FIRE} if self.mode == "turn" else {STRAFE, self.side, FIRE}
        self.mode = ""
        if red0 is not None and f["red"] - red0 >= HIT_RED:
            self.count["hits"] += 1
            self.mode, self.left, self.side = "strafe", 2, self.rng.choice([LEFT, RIGHT])
            return {STRAFE, self.side, FIRE}
        if len(f["cols"]) >= TARGET_MIN:
            self.count["aims"] += 1
            cx = sum(f["cols"]) / len(f["cols"])
            if abs(cx - W / 2) <= CENTRE:
                return {FIRE}
            return {LEFT if cx < W / 2 else RIGHT, FIRE}
        if FWD in self.keys and f["diff"] is not None and f["diff"] < WALL_DIFF:
            self.count["walls"] += 1
            self.mode, self.left, self.side = "turn", self.rng.randint(2, 5), self.rng.choice([LEFT, RIGHT])
            return {self.side, FIRE}
        if self.tick % 20 == 0:                  # a short sweep, to see more of the room
            self.mode, self.left, self.side = "turn", 1, self.rng.choice([LEFT, RIGHT])
            return {self.side}
        return {FWD}


class Seen:
    """#130: the status bar read once every `every` frames; the latest reading written atomically for the host, the events counted."""

    def __init__(self, wad: str, path: str, every: int):
        self.path, self.every, self.n, self.last, self.bar, self.font = path, every, 0, None, None, None
        self.count = {e: 0 for e in ("reads", "frags", "self-kills", "pickups", "hits", "deaths")}
        self.ms = 0.0
        if perception is None:
            print("brain: no perception module: it plays without reading its status bar", file=sys.stderr, flush=True)
            return
        try:
            self.font = perception.Font.from_wad(wad)
        except perception.FontError as e:
            print(f"brain: no status bar font ({e}): it plays without reading its status bar", file=sys.stderr, flush=True)

    def frame(self, frame: bytes) -> dict | None:
        self.n += 1
        if self.font is None or self.n % self.every:
            return None
        t0 = time.process_time()
        p = perception.perceive(frame, self.font)
        self.ms += (time.process_time() - t0) * 1000
        prev = None   # alive or dead: as the last read said; the numbers: as the last read that showed the bar (death hides it)
        if self.last is not None:
            prev = dict(self.bar or self.last, dead=self.last["dead"], statusbar=self.last["statusbar"])
        ev = perception.events(prev, p)
        for e, k in (("frag", "frags"), ("self-kill", "self-kills"), ("pickup", "pickups"), ("hit", "hits"), ("died", "deaths")):
            self.count[k] += ev.count(e)
        self.count["reads"] += 1
        self.last = p
        if p["statusbar"]:
            self.bar = p
        p = dict(p, events=ev, at=round(time.time(), 1))
        try:
            with open(self.path + ".new", "w") as f:
                json.dump(p, f, sort_keys=True)
            os.replace(self.path + ".new", self.path)
        except OSError:
            pass
        return p

    def summary(self) -> str:
        c = self.count
        if self.font is None:
            return "no perception"
        ms = self.ms / c["reads"] if c["reads"] else 0
        return (f"perceived {c['reads']} times ({ms:.0f} ms each): {c['frags']} frags, {c['self-kills']} self-kills, {c['pickups']} pickups, "
                f"{c['hits']} hits, {c['deaths']} deaths")


def driven(path: str, now: float | None = None) -> set | None:
    """The keys a visitor holds (#122), or None: no file, or older than DRIVE_FRESH, or not what the streamer writes."""
    try:
        if (now if now is not None else time.time()) - os.stat(path).st_mtime > DRIVE_FRESH:
            return None
        with open(path, "rb") as f:
            hold = json.loads(f.read(4096)).get("hold")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(hold, list):
        return None
    keys: set = set()
    for k in hold:
        keys |= DRIVE_MAP.get(k, set()) if isinstance(k, str) else set()
    return keys


def press(old: set, new: set, display: str) -> None:
    args = [a for k in sorted(old - new) for a in ("keyup", k)] + [a for k in sorted(new - old) for a in ("keydown", k)]
    if args:
        subprocess.run(["xdotool", *args], env={"DISPLAY": display}, check=False)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--profile", default="pattern", choices=["pattern", "random", "reflex"])
    ap.add_argument("--pattern", default="a")
    ap.add_argument("--seconds", type=float, required=True)
    ap.add_argument("--fps", type=float, default=5)
    ap.add_argument("--display", default=":99")
    ap.add_argument("--drive-file", default="/tmp/drive")   # #122
    ap.add_argument("--wad", default="/opt/wad/freedm.wad")   # #130: the status bar's font
    ap.add_argument("--perception-file", default="/tmp/perception.json")
    a = ap.parse_args(argv)
    brain = Brain(a.profile, a.pattern, a.fps)
    grab = None
    if a.profile == "reflex":   # one ffmpeg for the whole session: raw frames on its stdout, a frame every 1/fps s
        grab = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-draw_mouse", "0", "-f", "x11grab", "-framerate", str(a.fps),
                                 "-video_size", f"{W}x{H}", "-i", a.display, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)
    end, frames, keys, ticks_driven = time.monotonic() + a.seconds, 0, set(), 0
    seen = Seen(a.wad, a.perception_file, max(1, round(a.fps))) if grab is not None else None
    try:
        while time.monotonic() < end:
            frame = None
            if grab is not None:
                frame = grab.stdout.read(FRAME)
                if len(frame) < FRAME:            # the grabber stopped: the rest of the session is the pattern
                    frame, grab = None, None
                else:
                    frames += 1
                    if seen is not None:
                        seen.frame(frame)
            else:
                time.sleep(1 / a.fps)
            new = brain.decide(frame)
            held = driven(a.drive_file)
            if held is not None:   # a visitor drives: their keys, the brain's decision dropped for this tick
                new, ticks_driven = held, ticks_driven + 1
            press(keys, new, a.display)
            keys = new
    finally:
        press(keys, set(), a.display)
        if grab is not None:
            grab.kill()
    c = brain.count
    print(f"brain {a.profile}: {frames} frames, {c['walls']} walls, {c['aims']} aims, {c['hits']} hits, {ticks_driven} ticks driven"
          + (f"; {seen.summary()}" if seen is not None else ""), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
