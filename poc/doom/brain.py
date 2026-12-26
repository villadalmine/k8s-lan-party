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
- `tactical` (#132): a state machine on what `reflex` sees and what perception reads (#130): explore, fight, search (an enemy just lost:
  it turns to where it was last seen, a short memory), flee (low health: it backs away sidestepping), dead (Use). Its weapon is chosen by
  a score (utility: ammo, the target's distance, safety), and one rule keeps it alive: **never a rocket at a wall or at a target this
  close** (the blast kills the shooter: Odamex's "should have stood back"); it switches to the shotgun, the chaingun or the pistol.
- `team` (#133): `tactical` in a team match (server.sh GAME=team). Its client draws every teammate in magenta (Odamex's own option, any
  player has it) and every foe in the green it aims at, so one look tells them apart. It never fires with a teammate in the line of fire,
  nor a rocket with one in sight; exploring, it follows a teammate for a while, then goes its own way (the map split); and it shares what
  it sees on the game's own team chat (a key each: "enemy here", "need help"), which the other robots, and people on its team, read. A
  call makes the others go to the teammate they see, or look around. In a match without teams it plays as `tactical`.

Driven (#122): while /tmp/drive holds keys newer than DRIVE_FRESH seconds (a visitor of the live page drives this robot: the host's
streamer writes them), those keys are pressed instead of the brain's; when they stop coming the brain plays again. Only the names of
DRIVE_MAP become keys: never text, never the console. A session does not end under its driver (#186): past its time it goes on until no
key came for DRIVE_KEEP seconds, DRIVE_MORE seconds at most, and only while the server still sends (a server gone: join again), so the robot never leaves the match and joins again in the middle of a drive.

Where am I (#177): the robot's own game says where its player stands and faces (Odamex's `idmypos`, a readout any player can turn on; the
client prints it in its own log, never the server's word). Every profile reads it there; twice a second /tmp/where.json has the position, the
heading, the map's sector (wadmap.py) and the place on the map's picture, for the host's drive map.

Perception (#130): with frames (`reflex`), once a second it reads its own status bar (perception.py: the WAD's own font, no model): ammo,
health, armour, frags, the ammo counters, and the events between two reads (hit, pickup, frag, self-kill, died, respawned). The latest
reading goes to /tmp/perception.json (for the host and the lab); the counts go in the summary line. The next rungs decide on it (#132).

Free software only (Odamex, FreeDM, Xvfb, ffmpeg, xdotool, Python's standard library); CPU only. The frames never leave the pod.

    brain.py --profile reflex --seconds 600 [--pattern a] [--fps 5] [--display :99]

It prints one summary line at the end: the profile, the frames read and what it did (`walls`, `aims`, `hits`). Exit 0.
"""
import argparse
import json
import math
import os
import random
import re
import struct
import subprocess
import sys
import time
from pathlib import Path

try:   # #130: beside this file in the image (/usr/local/bin) and in the repository (poc/doom)
    import perception
except ImportError:   # pragma: no cover: an image without it plays without perception
    perception = None
try:   # #189: the way to somewhere
    import routes
    import seat as seats   # #210
except ImportError:   # pragma: no cover
    routes = None
try:   # #177: the map, to say which sector a position is in and where on its picture
    import wadmap
except ImportError:   # pragma: no cover
    wadmap = None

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
BACK = "Down"
SLOT = {"pistol": "2", "shotgun": "3", "chaingun": "4", "rockets": "5"}   # the weapon keys (Odamex's default binds 1-7)
CALLS = {"enemy here": "F9", "need help": "F10"}   # #133: what a robot says on the team chat, and the key client.sh binds each to
CALL_EVERY = 25          # ticks (5 s) between two calls of one robot
HEARD = 25               # ticks (5 s) a teammate's call is acted on
LINE = 48                # a teammate this near the middle column (pixels, either side of what is seen of them) is in the line of fire: the super
                         # shotgun spreads 11 degrees each way (40 pixels), and they move while the shot is on its way
WARY = 5                 # ticks (1 s) a teammate just seen there still holds the fire: they cross faster than 5 looks a second
FOLLOW = 50              # ticks (10 s) of following a teammate, then as many of going its own way
CLOSE = 120              # #132: this many enemy samples (4 x 4 pixels each; a far marine is ~15, one point-blank several hundred): a rocket's blast reaches back
LOW_HEALTH = 30          # under this, tactical flees
MEMORY = 10              # ticks (2 s at 5 fps) an enemy just lost is searched for where it was last seen
TURN_SLOW = 8.8          # degrees (#188): Doom turns 1.76 degrees a tic for the first five, then 7.03; measured in Odamex 12.3.0 with idmypos
TAP_MAX = 0.18           # s: a longer turn is a key held to the next look
GAP = 16                 # pixels without the foes' colour between two of them
AIMED = 6                # pixels (2 degrees): nearer the middle column than this there is nothing to correct
# #190: difficulty. What a person has and a program lacks: it takes a moment to react, and the hand is not exact. Never its health or its
# damage: every robot plays by the same rules. (looks with a foe in sight, of the last NOTICE, before it reacts, the aim's error in degrees (one sigma), after a lost foe or not)
SKILLS = {"easy": (4, 12.0, False), "normal": (1, 5.0, True), "hard": (0, 0.0, True)}
NOTICE = 10              # looks (2 s): a foe glimpsed again and again is noticed, not only one that stands still in sight
SIDES = ("a", "d")       # a step left and right that leaves the turn keys free: the robot walks one way and looks another
GLANCE = (80.0, 20)      # degrees to each side of its way it looks while it walks, and the looks a whole sweep takes (4 s)
LOOK_TURN = 26.0         # degrees a turn key held for a whole look turns
NEAR = 100               # units: a rocket's blast at a wall this close reaches back
HIT_BAR = 20.0           # the status bar's jump of red with a wound's flash (recorded: 54 and more; turning, 3 and less)
SPIN = 12                # looks to turn all the way round: hit by somebody it does not see
WOBBLE = 5               # looks an aim error lasts: a hand that is off stays off for a moment
DRIVE_MAP = {"up": {FWD}, "down": {"Down"}, "left": {LEFT}, "right": {RIGHT}, "fire": {FIRE}, "use": {USE},
             "strafe-left": {STRAFE, LEFT}, "strafe-right": {STRAFE, RIGHT}}   # #122: the page's key names, and nothing else
DRIVE_FRESH = 1.5
DRIVE_KEEP = 60          # #186: a visitor's keys came this recently: still driven (drive.py's drive_idle_seconds; between keys nothing is written)
LINK_LOST = 10           # #186: nothing received from the server for this long: the match is gone, the session ends on time
DRIVE_MORE = 660         # #186: a session goes on this long at most for its driver (drive.py's drive_max_seconds and the idle minute)
PATTERNS = {"a": (RIGHT, 2.5, 0.8), "b": (LEFT, 2.0, 1.2), "c": (RIGHT, 1.5, 1.5)}   # turn, its seconds, then forward seconds


def enemy(r: int, g: int, b: int) -> bool:
    """A foe's colour in a team match: Odamex's default marine green. It is the colour of the medikits and armours too, and a robot aims at
    those (#188): with no teammates to tell apart, foes are drawn in magenta instead (`marked`)."""
    return g >= 90 and g > r + 45 and g > b + 45


def marked(r: int, g: int, b: int) -> bool:
    """The magenta client.sh asks Odamex to draw teammates in (#133), or every foe where there are no teams (#188). The game draws with Doom's
    256 colours: magenta is one of them and nothing on the map is near it (cyan is not, and comes out green)."""
    return r >= 60 and b >= 60 and r > g + 45 and b > g + 45


LOOKS = ("reflex", "tactical", "team", "detector")   # the profiles that look at the screen
STATES = ("tactical", "team", "detector")             # and those that play by the state machine
SHADES = [bytes(c) for c in ((255, 0, 255), (207, 0, 207), (159, 0, 155), (111, 0, 107), (255, 123, 255))]   # every magenta of Doom's 256 colours


def far_foe(frame: bytes) -> list:
    """The (x, y) of every pixel of a foe's exact colour. One sample in 4 x 4 loses a foe from about 300 units on; whole, the picture shows one
    at 1000: a pixel or two, and nothing else has that colour. A search in C: under a millisecond."""
    view, out = frame[BAND[0] * W * 3:BAND[1] * W * 3], []
    for shade in SHADES:
        k = view.find(shade)
        while k >= 0 and len(out) < 1000:
            if k % 3 == 0:
                out.append((k // 3 % W, BAND[0] + k // 3 // W))
            k = view.find(shade, k + 1)
    return out


def tap(pixels: float) -> float:
    """#188: how long to hold a turn key so the view turns to what is `pixels` off the middle column (the view is 90 degrees wide).
    A key held for a whole look (200 ms) turns 23 to 30 degrees: past any target. Measured: 47 ms 3.5 degrees, 137 ms 8.8, 177 ms 15.8,
    217 ms 23 to 30, 316 ms 51."""
    return tap_degrees(math.degrees(math.atan(abs(pixels) / (W / 2))))


def tap_degrees(deg: float) -> float:
    return deg * 0.0156 if deg <= TURN_SLOW else 0.137 + (deg - TURN_SLOW) * 0.0042


def standing(samples: list, below=None) -> list:
    """#188: of the samples (x, y) in the foes' colour, the columns of the foe to aim at: the biggest one on its feet. Samples further apart
    than GAP are two of them (the middle of two foes is nobody). A body on the floor keeps its colour: it is wider than tall and all of it
    under the horizon; a robot fired at one for half a minute. `below(x, y)`: whether the map has a lower floor there."""
    groups: list[list] = []
    for s in sorted(samples):
        if groups and s[0] - groups[-1][-1][0] <= GAP:
            groups[-1].append(s)
        else:
            groups.append([s])
    up = []
    for g in groups:
        rows = [y for _, y in g]
        if len(g) < TARGET_MIN and min(rows) > VIEW_H / 2 + 3 and not (below and below(g[len(g) // 2][0], min(rows))):
            # a few pixels (far_foe): somebody standing on this floor reaches the horizon; on a lower one, not
            continue
        if min(rows) >= VIEW_H / 2 and g[-1][0] - g[0][0] > max(rows) - min(rows):
            continue
        up.append([x for x, _ in g])
    return max(up, key=len, default=[])


def detected(things: list, frame: bytes, team: bool = False) -> list:
    """#134: what `features` calls the foe's columns, from the detector's boxes: the biggest player in sight, a sample per 4 x 4 pixels of
    about half its box, as many as its colour gave. A body, an item, a weapon is never a foe. In a team match a player with the
    teammates' magenta on is no foe."""
    best, area = None, 0.0
    for kind, _, x0, y0, x1, y1 in things:
        if kind != "enemy" or (x1 - x0) * (y1 - y0) <= area:
            continue
        if team and any(marked(*frame[(y * W + x) * 3:(y * W + x) * 3 + 3]) for y in range(int(y0), int(y1), 2) for x in range(int(x0), int(x1), 2)):
            continue
        best, area = (x0, x1), (x1 - x0) * (y1 - y0)
    if best is None:
        return []
    n = max(TARGET_MIN, round(area / 32))
    return [best[0] + (best[1] - best[0]) * (i + 0.5) / n for i in range(n)]


def features(frame: bytes, prev: bytes | None, team: bool = True, below=None) -> dict:
    """What `reflex` needs from a frame (and the one before): the grey change, the red tint, the enemy samples' columns; #133: the
    teammates' columns too (all of the view: one point-blank fills it from top to bottom), left out of the red: magenta is no wound.
    #188: with no `team`, whoever is magenta is a foe, and green is a medikit."""
    diff = n = seen = 0
    red = 0
    foes, friends = [], []
    for y in range(0, VIEW_H, STEP):
        row = y * W
        for x in range(0, W, STEP):
            i = (row + x) * 3
            r, g, b = frame[i], frame[i + 1], frame[i + 2]
            magenta = marked(r, g, b)
            if BAND[0] <= y < BAND[1] and (enemy(r, g, b) if team else magenta):
                foes.append((x, y))
            if magenta:
                seen += 1
                if team:
                    friends.append(x)
            else:
                red += r - g
            if prev is not None and not (WEAPON[0] <= x < WEAPON[1] and y >= WEAPON[2]):
                diff += abs((r + g + b) - (prev[i] + prev[i + 1] + prev[i + 2])) / 3
                n += 1
    cols = [x for x, _ in foes] if team else standing(foes, below)
    if not team and len(cols) < TARGET_MIN:
        far = standing(far_foe(frame), below)   # as many as a target needs, spread over what is seen of it
        cols = [far[i * len(far) // TARGET_MIN] for i in range(TARGET_MIN)] if far else cols
    samples = (VIEW_H // STEP) * (W // STEP)
    bar = [frame[i] - frame[i + 1] for y in range(VIEW_H + 4, H, 8) for i in range(y * W * 3, (y + 1) * W * 3, 24)]
    return {"diff": diff / n if n else None, "red": red / max(1, samples - seen), "bar": sum(bar) / len(bar), "cols": cols, "friends": friends}


class Brain:
    """The decision: `decide(frame)` returns the set of keys to hold until the next frame. State is kept between ticks."""

    def __init__(self, profile: str, pattern: str = "a", fps: float = 5, rng: random.Random | None = None, team: bool = True,
                 skill: str = "hard"):
        if profile not in ("pattern", "random", *LOOKS):
            raise ValueError(f"unknown profile {profile}")
        self.react, self.sigma, self.hunts = SKILLS[skill]   # #190
        self.sight, self.error = [], 0.0       # the last looks, with a foe in sight or not; the aim's error now
        self.eyes, self.seen_things = None, []   # #134: the detector, and what it saw last
        self.guide, self.at = None, None   # #189: the way to somewhere (routes.Guide), and where it stands: (x, y, the heading)
        self.told = None   # #210: what an agent's order says to do now (seat.py)
        self.has_team = team   # a side in a team match: without one client.sh binds no calls, and F9 and F10 are the game's own (its menus)
        self.profile, self.fps, self.rng = profile, fps, rng or random.Random()
        self.turn, turn_s, fwd_s = PATTERNS.get(pattern, PATTERNS["c"])
        self.cycle = (max(1, round(turn_s * fps)), max(1, round(fwd_s * fps)))
        self.tick, self.prev, self.prev_red, self.keys = 0, None, None, set()
        self.mode, self.left, self.side = "", 0, LEFT
        self.count = {"walls": 0, "aims": 0, "hits": 0, "held": 0, "switches": 0, "flees": 0, "searches": 0,
                      "spared": 0, "follows": 0, "calls": 0, "heard": 0}   # the last four: team
        self.state, self.seen_at, self.seen_side, self.at_wall, self.p = "explore", -10 ** 9, RIGHT, 0, None   # tactical
        self.pressed, self.pressed_at, self.pressed_from, self.lacks = None, -10 ** 9, None, {}   # the last weapon key, slots not owned
        self.bar, self.was = None, None        # the status bar's red a look ago; where it stood then
        self.spin = 0        # looks left of turning round after a hit from nobody in sight
        self.foe_at = None   # the heading a foe was last seen in
        self.friends, self.called_at, self.heard_at, self.ahead_at, self.together = [], -10 ** 9, -10 ** 9, -10 ** 9, 0   # team

    def decide(self, frame: bytes | None, seen: dict | None = None) -> set:
        """`seen`: perception's latest reading (#130), for `tactical`; None when there is none yet."""
        self.tick += 1
        self.tap = None   # #188: (key, seconds) of a turn shorter than the time to the next look
        if self.profile == "pattern" or (self.profile in LOOKS and frame is None):   # no frames: the old pattern
            keys = self.pattern() - ({FIRE} if self.profile == "team" else set())   # blind among teammates: never firing
        elif self.profile == "random":
            keys = self.random()
        elif self.profile in ("tactical", "detector"):
            keys = self.tactical(frame, seen)
        elif self.profile == "team":
            keys = self.team(frame, seen)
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
        f = features(frame, self.prev, self.has_team)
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


    # --- tactical (#132) ------------------------------------------------------------------------------------------------
    def tactical(self, frame: bytes, seen: dict | None, f: dict | None = None) -> set:
        f = f or self.features(frame)
        self.prev, red0, self.prev_red = frame, self.prev_red, f["red"]
        self.p = seen
        if f["red"] >= DEAD_RED or (seen and seen.get("dead")):
            self.state, self.mode = "dead", ""
            self.foe_at, self.seen_at, self.sight, self.spin = None, -99, [], 0   # what it was after belongs to the life before
            if self.guide is not None:
                self.guide.reborn()
            return set() if USE in self.keys else {USE}
        if FWD in self.keys and f["diff"] is not None and f["diff"] < WALL_DIFF:
            self.at_wall = self.tick
        if self.at is not None:
            x, y, deg = self.at
            stuck = FWD in self.keys and self.was and math.dist(self.was, (x, y)) < 4   # its back or its side at a wall says nothing of ahead
            if stuck or self.guide is not None and self.guide.grid.stops(x, y, deg, NEAR, any(abs(c - W / 2) <= AIMED for c in f["cols"])):
                self.at_wall = self.tick   # looking about as it walks, the picture changes at a wall too: the map and its place tell
            self.was = x, y
        self.sight = (self.sight + [len(f["cols"]) >= TARGET_MIN])[-NOTICE:]
        target = self.sight[-1] and sum(self.sight) > self.react
        if not target and self.react:   # not noticed yet: nothing it does knows of it, a shot in the middle of a turn neither
            f = dict(f, cols=[])
        if self.sigma and self.tick % WOBBLE == 0:
            self.error = self.rng.gauss(0, self.sigma)
        if target:
            self.seen_at, cx = self.tick, sum(f["cols"]) / len(f["cols"])
            self.seen_side = LEFT if cx < W / 2 else RIGHT
            if self.at is not None:
                self.foe_at = (self.at[2] - math.degrees(math.atan((cx - W / 2) / (W / 2)))) % 360
        health = seen.get("health") if seen else None
        bar0, self.bar = self.bar, f["bar"]
        hit = red0 is not None and f["red"] - red0 >= HIT_RED
        if hit and bar0 is not None and self.guide is not None and f["bar"] - bar0 < HIT_BAR:
            hit = False   # a wound's flash tints the status bar too; turning to a red wall does not
        if hit:
            self.count["hits"] += 1
        low = isinstance(health, int) and health < LOW_HEALTH
        if target:
            self.spin = 0
        elif hit and not low and self.hunts and self.tick - self.seen_at > MEMORY and self.guide is not None and self.at is not None:
            self.spin, hit = SPIN, False
        # the state: flee when hurt and in danger, fight a target, search a target just lost, explore otherwise
        if low and (target or hit) and self.told != "hunt" or self.told == "retreat" and target:
            self.state = "flee"
        elif target:
            self.state = "fight"
        elif self.tick - self.seen_at <= MEMORY:
            self.state = "search"
        else:
            self.state = "explore"
        if self.mode and self.left > 0:          # finishing a turn or a strafe
            self.left -= 1
            keys = {self.side} if self.mode == "turn" else {STRAFE, self.side}
            return keys | self.fire(len(f["cols"]))
        self.mode = ""
        switch = self.weapon(len(f["cols"]))
        if switch:
            return {switch}
        if self.state == "flee":
            self.count["flees"] += 1
            self.mode, self.left, self.side = "strafe", 2, self.rng.choice([LEFT, RIGHT])
            return {BACK, STRAFE, self.side} | self.fire(len(f["cols"]))
        if hit:
            self.mode, self.left, self.side = "strafe", 2, self.rng.choice([LEFT, RIGHT])
            return {STRAFE, self.side} | self.fire(len(f["cols"]))
        if self.state == "fight":
            self.count["aims"] += 1
            return self.aim(f["cols"]) | self.fire(len(f["cols"]))
        if self.guide is not None and self.at is not None:   # it knows where it is: on its way, not wandering
            return self.walk(seen)
        if self.state == "search":
            self.count["searches"] += 1
            return {self.seen_side}
        if self.at_wall == self.tick:            # at a wall: turn away, never firing (a rocket here is a suicide)
            self.count["walls"] += 1
            self.mode, self.left, self.side = "turn", self.rng.randint(2, 5), self.rng.choice([LEFT, RIGHT])
            return {self.side}
        if self.tick % 20 == 0:
            self.mode, self.left, self.side = "turn", 1, self.rng.choice([LEFT, RIGHT])
            return {self.side}
        return {FWD}

    def below(self, col: float, row: float) -> bool:
        """Whether what is seen at this place of the view is, by the map, over a lower floor."""
        x, y, deg = self.at
        off = (col - W / 2) / (W / 2)
        return self.guide.grid.over(x, y, deg - math.degrees(math.atan(off)), (row - VIEW_H / 2) / (W / 2) / math.hypot(1, off))

    def features(self, frame: bytes) -> dict:
        f = features(frame, self.prev, self.has_team, self.below if self.guide is not None and self.at is not None else None)
        if self.eyes is not None:   # #134: whoever it sees, in whatever colour
            self.seen_things = self.eyes.look(frame)
            f["cols"] = detected(self.seen_things, frame, self.has_team)
        return f

    def aim(self, cols: list) -> set:
        """#188: the turn that brings the foe to the middle column: a tap when it is short, the key held to the next look when not."""
        cx = sum(cols) / len(cols) + self.error * (W / 2) * math.pi / 180   # near the middle a degree is 2.8 pixels
        if abs(cx - W / 2) <= AIMED:
            return set()
        turn, secs = LEFT if cx < W / 2 else RIGHT, tap(cx - W / 2)
        if secs <= TAP_MAX:
            self.tap = turn, secs
        return {turn}

    def walk(self, seen: dict | None) -> set:
        """#189: a step of the way the guide leads: turn to it, walk when it is roughly ahead."""
        x, y, deg = self.at
        now = self.tick / self.fps
        if self.state == "search":
            self.count["searches"] += 1
            if self.foe_at is not None and self.hunts and self.told in (None, "hunt"):      # just lost: after it, once
                self.guide.chase(x, y, self.foe_at, now)
        self.foe_at = None
        if self.told == "hold":               # #210: it stays, looking all around
            self.tap = RIGHT, tap_degrees(15)
            return {RIGHT}
        lead = self.guide.lead(x, y, seen, now)
        self.count.update(self.guide.count)   # for the host: /tmp/perception.json
        if lead is None:
            return {FWD}
        way, _, use = lead
        keys = {USE} if use else set()
        glance = GLANCE[0] * math.sin(2 * math.pi * self.tick / GLANCE[1])
        if use or self.guide.blocked:         # Use opens what is ahead
            glance = 0.0
        elif self.guide.goal is None:         # after a foe: eyes on where it went
            glance /= 4
        off = (deg - way + glance + 180) % 360 - 180   # what it looks at next is to the right (+) or the left
        turned = 0.0
        if self.spin > 0:
            self.spin -= 1
            keys.add(self.seen_side)
            turned = LOOK_TURN if self.seen_side == RIGHT else -LOOK_TURN
        elif abs(off) > 3:
            turn, secs = RIGHT if off > 0 else LEFT, tap_degrees(abs(off))
            keys.add(turn)
            turned = max(-LOOK_TURN, min(LOOK_TURN, off))
            if secs <= TAP_MAX:
                self.tap = turn, secs
        side = (deg - turned / 2 - way + 180) % 360 - 180   # its way, seen from where it faces halfway through this look: + to the right
        if abs(side) < 67:
            keys.add(FWD)
        elif abs(side) > 113:
            keys.add(BACK)
        if 23 < abs(side) < 157:
            keys.add(SIDES[side > 0])
        return keys

    # --- team (#133) ----------------------------------------------------------------------------------------------------
    def hear(self, calls: list) -> None:
        """What teammates said on the team chat since the last tick (GameLog)."""
        self.count["heard"] += len(calls)
        if calls and self.tick - self.heard_at > 3 * HEARD:   # the same trouble said again is not answered again at once
            self.heard_at = self.tick

    def friend_ahead(self) -> bool:
        if any(abs(x - W / 2) <= LINE for x in self.friends):   # each by itself: two teammates apart leave a clear shot between them
            self.ahead_at = self.tick
        return self.tick - self.ahead_at < WARY

    def team(self, frame: bytes, seen: dict | None) -> set:
        f = self.features(frame)
        self.friends = f["friends"]   # one sample is enough to hold fire: a teammate far away is a pixel; also in the first look after a respawn
        keys = self.tactical(frame, seen, f)
        if self.state == "dead":
            self.friends = []
            return keys
        n, health = len(self.friends), (seen or {}).get("health")
        self.friend_ahead()   # looked at every tick, firing or not: the memory of where they were
        if n and FIRE not in keys and not keys & set(SLOT.values()) and self.state == "fight" and self.friend_ahead():   # a foe behind a teammate: step aside for a clear shot
            cx = sum(f["cols"]) / len(f["cols"]) if f["cols"] else W / 2
            self.tap = None   # the aim's short turn: this key is held for the whole look
            return {STRAFE, LEFT if cx < sum(self.friends) / n else RIGHT}
        say = None
        if self.has_team and self.tick - self.called_at >= CALL_EVERY:
            if isinstance(health, int) and 0 < health < LOW_HEALTH and self.state != "explore":   # hurt with a foe about, not hurt and alone
                say = "need help"
            elif self.state == "fight":
                say = "enemy here"
        if say:
            self.called_at = self.tick
            self.count["calls"] += 1
            return keys | {CALLS[say]}
        if self.state != "explore" or self.mode or self.at_wall == self.tick or keys != {FWD}:
            return keys
        if self.guide is not None and self.at is not None:   # #189: on its way, each to its own things; near each other by chance only
            return keys
        # nothing in sight: with a teammate, or alone. A call heard: to the teammate in sight, or a look around
        called = self.tick - self.heard_at <= HEARD
        if n < TARGET_MIN:
            if called and self.tick - self.heard_at < 10:
                return {self.seen_side}
            self.together = max(0, self.together - 1)
            return keys
        cx = sum(self.friends) / n
        side = LEFT if cx < W / 2 else RIGHT
        if n >= CLOSE or (self.together >= FOLLOW and not called):   # on top of them, or long enough together: the other way
            self.together = 2 * FOLLOW if self.together >= FOLLOW else self.together
            self.mode, self.left, self.side = "turn", 3, RIGHT if side == LEFT else LEFT
            return {self.side}
        self.together += 1
        self.count["follows"] += 1
        return {FWD} if abs(cx - W / 2) <= CENTRE else {FWD, side}

    def rockets_in_hand(self) -> bool:
        """Conservative (a rocket at a wall kills): yes with no reading (no font, the bar hidden), when the ammo in hand equals the
        rockets' count (two counters may match, then the weapon name is unknown), and for a second after pressing its key (the reading
        is up to a second old)."""
        p = self.p
        if not p or not p.get("statusbar"):
            return True
        if p.get("weapon") == "rocket launcher" or (p.get("ammo") is not None and p.get("ammo") == p.get("rockets")):
            return True
        return self.pressed == "rockets" and self.tick - self.pressed_at <= 6

    def fire(self, samples: int) -> set:
        """Fire, unless it is the rocket launcher and the blast would reach back: a target this close, or a wall just met."""
        if samples < TARGET_MIN:
            return set()
        if self.friend_ahead() or (self.friends and self.rockets_in_hand()):   # #133: never at, or through, a teammate; a blast reaches wide
            self.count["spared"] += 1
            return set()
        if self.rockets_in_hand() and (samples >= CLOSE or self.tick - self.at_wall <= 3):
            self.count["held"] += 1
            return set()
        return {FIRE}

    def weapon(self, samples: int) -> str | None:
        """Utility: each weapon with ammo, and not found missing, gets a score for this moment (rockets best at a far target, below
        everything at a close one, at a wall or with nothing in sight); the best one's key when it is not in hand. It switches only to
        leave the rocket launcher or to fight a target in sight (no thrashing while exploring), at most once a second, with a reading.
        A key that did not change the weapon by the next reading is a weapon it does not own: left out for 30 s (ammo alone is not the
        weapon: 50 bullets at respawn, shells without a shotgun)."""
        p = self.p
        if not p or not p.get("statusbar") or self.tick % 5:
            return None
        in_hand = "rockets" if self.rockets_in_hand() else {"shotgun": "shotgun", "pistol or chaingun": "chaingun"}.get(p.get("weapon"))
        if self.pressed and self.tick - self.pressed_at >= 5:   # a reading after the key: did it take?
            if in_hand == self.pressed_from and in_hand != self.pressed:
                self.lacks[self.pressed] = self.tick
            self.pressed = None
        self.lacks = {k: t for k, t in self.lacks.items() if self.tick - t < 150}
        # #133: a teammate in sight counts as close: no rocket may be fired then, so another weapon
        target, close = samples >= TARGET_MIN, samples >= CLOSE or self.tick - self.at_wall <= 3 or bool(self.friends)
        ammo = {"rockets": p.get("rockets") or 0, "shotgun": p.get("shells") or 0, "chaingun": p.get("bullets") or 0,
                "pistol": p.get("bullets") or 0}
        base = {"rockets": 3, "shotgun": 2, "chaingun": 1, "pistol": 0}
        score = {k: (-1 if k == "rockets" and (close or not target) else base[k]) for k in base
                 if ammo[k] > (9 if k == "chaingun" else 0) and k not in self.lacks}
        if not score or in_hand is None:   # nothing to choose, or the weapon in hand unknown (fist, super shotgun...): no blind keys
            return None
        best = max(score, key=lambda k: score[k])
        if in_hand == best or (in_hand == "chaingun" and best == "pistol"):
            return None
        if in_hand == "rockets" and score.get("rockets", -1) >= 0:
            return None   # rockets in hand at a far target: keep them
        if in_hand == "rockets" or target:
            self.count["switches"] += 1
            self.pressed, self.pressed_at, self.pressed_from = best, self.tick, in_hand
            return SLOT[best]
        return None


class Pace:
    """#183: the brain decides at most `fps` times a second, by the clock. In the first session after a pod started, ffmpeg handed over
    frames about 4 times faster than asked (11979 and 20974 frames in a 600 s session instead of ~3000): two frames in a row were nearly
    the same picture, so "forward did not move it" read as a wall every tick, and every turn and memory counted in ticks was 4 times
    shorter. A tactical robot stood turning at walls (0 aims in the lab). A tick is now a tick of time, whatever the grabber does."""

    def __init__(self, fps: float):
        self.period, self.next = 1.0 / max(0.5, fps), None

    def due(self, now: float) -> bool:
        """True for a frame to decide on. A frame a quarter period early still counts (frames at fps jitter); far behind, the cadence
        starts again from now rather than catching up in a burst."""
        if self.next is not None and now < self.next - 0.25 * self.period:
            return False
        base = now if self.next is None or now - self.next > self.period else self.next
        self.next = base + self.period
        return True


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

    def frame(self, frame: bytes, brain_count: dict | None = None) -> dict | None:
        self.n += 1
        if self.font is None or self.n % self.every:
            return None
        t0 = time.process_time()
        p = perception.perceive(frame, self.font)
        self.ms += (time.process_time() - t0) * 1000
        # dead until a bar shows health again: the death scoreboard hides the bar and is not always red (a robot opens no automap)
        was = self.last["dead"] if self.last is not None else False
        p["dead"] = p["dead"] or not p["statusbar"] or (was and not (p["statusbar"] and (p["health"] or 0) > 0))
        if p["red"] >= DEAD_RED:   # #214: under the red of a death a 1 was read as a 4, and the player told of a kill: the count waits for its next life
            p["frags"] = (self.bar or {}).get("frags")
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
        p = dict(p, events=ev, at=round(time.time(), 1), counts=dict(self.count), brain=dict(brain_count or {}))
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


class Screen:
    """#188: the robot's screen as it is now: the file Xvfb keeps its picture in (-fbdir, an XWD: a header, a colour map, the pixels in
    4 bytes). Through ffmpeg a frame was 0.4 to 0.6 s old when the brain decided on it: it fired where a foe had been."""

    def __init__(self, path: str):
        self.path, self.at = path, 0
        with open(path, "rb") as f:
            head = struct.unpack(">25I", f.read(100))
        size, width, height, bits, stride, colours = head[0], head[4], head[5], head[11], head[12], head[19]
        if (width, height, bits, stride) != (W, H, 32, W * 4) or head[7] != 0:   # least significant byte first: blue, green, red, nothing
            raise ValueError(f"{path}: {width}x{height}, {bits} bits")
        self.at = size + 12 * colours

    def frame(self) -> bytes:
        with open(self.path, "rb") as f:
            f.seek(self.at)
            raw = f.read(W * H * 4)
        if len(raw) < W * H * 4:
            raise OSError(f"{self.path}: cut short")
        out = bytearray(FRAME)
        out[0::3], out[1::3], out[2::3] = raw[2::4], raw[1::4], raw[0::4]
        return bytes(out)


class GameLog:
    """What this robot's own game printed since the last look. #133: the team chat (`robot-b: enemy here`): Odamex sends it to the team
    alone; only the words of CALLS count, whoever on the team says them, never this robot's own. #177: where its player is."""

    WHERE = re.compile(r"ang=(\d+);x,y,z=\((-?\d+),(-?\d+),(-?\d+)\)")

    def __init__(self, path: str, name: str):
        self.path, self.name, self.at, self.where = path, name, 0, None
        try:
            self.at = os.path.getsize(path)
        except OSError:
            pass

    def read(self) -> list:
        """The teammates' calls; `where` is (x, y, the heading in degrees: 0 east, 90 north) when the game said it since the
        last look, else None: a game that stopped has no place."""
        self.where = None
        try:
            with open(self.path, "rb") as f:
                f.seek(self.at)
                data = f.read(65536)
        except OSError:
            return []
        end = data.rfind(b"\n") + 1   # a line half written waits for the next look
        self.at += end
        out = []
        for line in data[:end].decode("utf-8", "replace").splitlines():
            m = self.WHERE.fullmatch(line.strip())
            if m:
                self.where = int(m.group(2)), int(m.group(3)), round(int(m.group(1)) * 360 / 65536) % 360
                continue
            who, _, what = line.strip().partition(": ")
            if what in CALLS and who != self.name:
                out.append((who, what))
        return out


class Where:
    """#177: where the robot is, for the host: /tmp/where.json, one line, at most twice a second and only when it changed or is a second old."""

    def __init__(self, wad: str, path: str, mapname: str = "MAP15"):
        self.path, self.at, self.map, self.last, self.sectors = path, -1e9, None, None, set()
        try:
            self.map = wadmap.Map(Path(wad).read_bytes(), mapname) if wadmap is not None else None
        except (OSError, ValueError, wadmap.WadError) as e:
            print(f"brain: no map ({e}): it does not say where it is", file=sys.stderr, flush=True)

    def put(self, where: tuple | None, now: float) -> dict | None:
        if where is None or self.map is None or now - self.at < (0.5 if where != self.last else 1.0):
            return None
        self.at, self.last = now, where
        x, y, deg = where
        px, py = self.map.on_picture(x, y)
        out = {"x": x, "y": y, "deg": deg, "sector": self.map.locate(x, y), "px": px, "py": py}
        self.sectors.add(out["sector"])
        try:
            with open(self.path + ".new", "w") as f:
                f.write(json.dumps(out, sort_keys=True) + "\n")
            os.replace(self.path + ".new", self.path)
        except OSError:
            pass
        return out


class Link:
    """#186: whether the game's server still sends: the pod's own count of UDP datagrams received (the game's are its only traffic, ~35 a
    second). Odamex says nothing when its server vanishes, and it never joins the new one by itself: only a new session does."""

    def __init__(self, path: str = "/proc/net/snmp"):
        self.path, self.count, self.at = path, None, None

    def alive(self, now: float) -> bool:
        try:
            with open(self.path) as f:
                n = [x.split()[1] for x in f if x.startswith("Udp:")][1]
        except (OSError, IndexError):
            return True   # it cannot tell
        if n != self.count or self.at is None:
            self.count, self.at = n, now
        return now - self.at <= LINK_LOST


def over(late: float, path: str, now: float | None = None, alive: bool = True) -> bool:
    """Whether the session ends, `late` seconds past its time: not while a visitor drives (#186) a robot that is in a match (`alive`),
    and never later than DRIVE_MORE."""
    if late < 0:
        return False
    if late >= DRIVE_MORE or not alive:
        return True
    try:
        return (now if now is not None else time.time()) - os.stat(path).st_mtime > DRIVE_KEEP
    except OSError:
        return True


def press(old: set, new: set, display: str) -> None:
    args = [a for k in sorted(old - new) for a in ("keyup", k)] + [a for k in sorted(new - old) for a in ("keydown", k)]
    if args:
        subprocess.run(["xdotool", *args], env={"DISPLAY": display}, check=False)


def act(old: set, new: set, short: tuple | None, display: str) -> set:
    """Press what the decision says; #188: a short turn (key, seconds) is let go of before the next look. Returns the keys still held."""
    if short and short[0] in new and short[0] in old:   # held from a long turn: up and down again, or the tap would go on from full speed
        press(old, old - {short[0]}, display)
        old = old - {short[0]}
    press(old, new, display)
    if short and short[0] in new:
        time.sleep(max(0.0, short[1] - 0.016))   # xdotool itself takes about 16 ms
        press(new, new - {short[0]}, display)
        new = new - {short[0]}
    return new


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--profile", default="pattern", choices=["pattern", "random", *LOOKS])
    ap.add_argument("--pattern", default="a")
    ap.add_argument("--seconds", type=float, required=True)
    ap.add_argument("--fps", type=float, default=5)
    ap.add_argument("--display", default=":99")
    ap.add_argument("--drive-file", default="/tmp/drive")   # #122
    ap.add_argument("--wad", default="/opt/wad/freedm.wad")   # #130: the status bar's font
    ap.add_argument("--perception-file", default="/tmp/perception.json")
    ap.add_argument("--name", default="")   # #133: its own name as the server gave it, so its own calls are not a teammate's
    ap.add_argument("--team", default="")   # #133: its side, client.sh's TEAM; none: no calls
    ap.add_argument("--skill", default="hard", choices=list(SKILLS))   # #190
    ap.add_argument("--screen-file", default="")   # #188: Xvfb's own picture
    ap.add_argument("--where-file", default="/tmp/where.json")   # #177
    ap.add_argument("--game-log", default="/tmp/.odamex/odamex.log")
    ap.add_argument("--seat", action="store_true")   # #210: an agent gives it orders (/tmp/order) and is told what it sees (/tmp/seat.json)
    ap.add_argument("--trace", default="")   # #188: a line of JSON per decision, to study a match against the other robot's own trace
    a = ap.parse_args(argv)
    trace = open(a.trace, "w", buffering=1) if a.trace else None
    pictures = open(a.trace + ".rgb", "wb") if a.trace else None   # and the frame of each, 192 kB
    brain = Brain(a.profile, a.pattern, a.fps, team=bool(a.team), skill=a.skill)
    if a.profile == "detector":   # its model or its runtime missing or changed: it stops here, never plays blind and calls it a detector
        from detector import Detector
        brain.eyes = Detector()
    grab = None
    screen = None
    if a.profile in LOOKS and a.screen_file:
        try:
            screen = Screen(a.screen_file)
        except (OSError, ValueError, struct.error) as e:
            print(f"brain: no screen file ({e}): it looks through ffmpeg, half a second late", file=sys.stderr, flush=True)
    if a.profile in LOOKS and screen is None:   # one ffmpeg for the whole session: raw frames on its stdout, a frame every 1/fps s
        grab = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-draw_mouse", "0", "-f", "x11grab", "-framerate", str(a.fps),
                                 "-video_size", f"{W}x{H}", "-i", a.display, "-vf", f"fps={a.fps:g}",   # #183: and at most fps out
                                 "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)
    end, frames, keys, ticks_driven = time.monotonic() + a.seconds, 0, set(), 0
    looked = 0.0
    pace, skipped, link = Pace(a.fps), 0, Link()
    seen = Seen(a.wad, a.perception_file, max(1, round(a.fps))) if grab is not None or screen is not None else None
    game, where = GameLog(a.game_log, a.name), Where(a.wad, a.where_file)
    if a.profile in STATES and where.map is not None and routes is not None:
        brain.guide = routes.Guide(routes.Grid(where.map), brain.rng, share=sum(a.name.encode()) % 2 if a.team else None)   # robot-a and robot-b differ
    seat = seats.Seat(brain.guide) if a.seat and brain.guide is not None else None
    if a.seat and seat is None:
        print("brain: no seat: the map or the profile gives no way to follow an order", file=sys.stderr, flush=True)
        return 2
    try:
        while not over(time.monotonic() - end, a.drive_file, alive=link.alive(time.monotonic())):
            frame = told = None
            if screen is not None:
                time.sleep(max(0.0, looked + 1 / a.fps - time.monotonic()))   # one decision every 1/fps s, however long the last one took
                looked = time.monotonic()
                try:
                    frame = screen.frame()
                    frames += 1
                    told = seen.frame(frame, brain.count)
                except OSError:                   # the screen is gone: the rest of the session is the pattern
                    screen = None
            elif grab is not None:
                frame = grab.stdout.read(FRAME)
                if len(frame) < FRAME:            # the grabber stopped: the rest of the session is the pattern
                    frame, grab = None, None
                else:
                    if not pace.due(time.monotonic()):   # #183: frames faster than fps are read and dropped, never decided on
                        skipped += 1
                        continue
                    frames += 1
                    if seen is not None:
                        told = seen.frame(frame, brain.count)
            else:
                time.sleep(1 / a.fps)
            calls = game.read()
            if a.profile == "team":
                brain.hear(calls)
            where.put(game.where, time.monotonic())
            brain.at = game.where
            if seat is not None:
                o = seat.step(game.where, seen.last if seen is not None else None)
                brain.told = o["do"] if o else None
            new = brain.decide(frame, seen.last if seen is not None else None)
            if seat is not None:   # after the decision: only now does it know whether a foe is in this very frame
                seat.look(frame, brain.sight[-1] if brain.sight else 0)
                seat.hear(told["events"] if told else [], told["frags"] if told else None)
                seat.tell(brain, game.where, seen.last if seen is not None else None, len([1 for s in brain.sight[-1:] if s]))
            held = driven(a.drive_file)
            if seat is not None and seats.by_hand(seat.manual_file, seat.lease_file):   # a person plays with their own keys (seat.py keys or lease): the brain holds none
                held = new = set()
            if held is not None:   # a visitor drives: their keys, the brain's decision dropped for this tick
                new, ticks_driven = held, ticks_driven + 1
            if trace is not None:
                pictures.write(frame if frame is not None else bytes(FRAME))
                cols = (features(frame, None, brain.has_team)["cols"] if frame is not None else [])
                print(json.dumps({"t": round(time.time(), 3), "at": game.where, "state": brain.state, "n": len(cols),
                                  "cx": round(sum(cols) / len(cols)) if cols else None, "keys": sorted(new), "tap": brain.tap,
                                  "weapon": (seen.last or {}).get("weapon") if seen is not None else None}), file=trace)
            keys = act(keys, new, None if held is not None else brain.tap, a.display)
    finally:
        press(keys, set(), a.display)
        if grab is not None:
            grab.kill()
        for f in (trace, pictures):
            if f is not None:
                f.close()
    c = brain.count
    print(f"brain {a.profile}: {frames} frames ({skipped} dropped), {c['walls']} walls, {c['aims']} aims, {c['hits']} hits, {ticks_driven} ticks driven"
          + (f", {c['held']} rockets held, {c['switches']} weapon switches, {c['flees']} flees, {c['searches']} searches"
             if a.profile in STATES else "")
          + (f", {c['spared']} shots held for a teammate, {c['follows']} follows, {c['calls']} calls, {c['heard']} heard" if a.profile == "team" else "")
          + ("; " + ", ".join(f"{n} {k}" for k, n in brain.guide.count.items()) if brain.guide is not None else "")
          + (f"; {seen.summary()}" if seen is not None else "")
          + f"; {len(where.sectors - {None})} sectors, {1000 * time.process_time() / max(1.0, a.seconds):.0f} ms of CPU a second; {a.skill}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
