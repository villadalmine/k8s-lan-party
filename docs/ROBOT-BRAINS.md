# The robots' brains: a ladder, one level at a time

The house match's robots are the project's way to learn, in the open, how a machine learns to play from what it sees. Each level of
the ladder (RFC #128) is built, measured on the same map, and kept only if it beats the level below. This page tells each level as
the idea, an analogy, and where the same idea is used for real.

**Fair by default.** A robot sees what a player sees: its own screen. When a level also knows the map, it is the same WAD file every
player has (FreeDM is free software). The server's truth (where everyone is) is never given to a robot.

## Level 0: pattern and random (#121)

- **What it does.** `pattern` repeats fixed moves (turn, run, fire); `random` presses a random set of keys every few ticks. Neither
  looks at the screen.
- **Idea.** A baseline: what any later level must beat.
- **Analogy.** A wind-up toy.
- **For real.** The control group of any experiment.

## Level 1: reflex (#121)

- **What it does.** Five times a second it reads a frame of its own screen (ffmpeg from its virtual screen) and decides by rules: the
  picture did not change while moving forward, so it is at a wall and turns; a player's colour near the middle of the view, so it
  aims and fires; the view turns red at once, so it was hit and sidesteps; the death screen, so it presses Use to come back.
- **Idea.** Classic computer vision: frame differences and colour masks, no learning.
- **Analogy.** A person who reacts to what is in front of them but has no idea of the building.
- **For real.** The first stage of many vision pipelines: cheap rules that filter before anything expensive runs.
- **Measured.** About 156 to 241m of CPU per robot against 138 to 151m for `pattern` (docs/CAPACITY.md). It also showed the next
  problem to solve: in one day of the week demo robot-a killed itself 215 times with its own rockets ("should have stood back"), because
  it fires at the wall it is facing. That is what tactics (level 3) is for.
- **Configured.** `poc/brains.yaml`, `mesh host bots`, `mesh host bot-profile` (#129).

## Level 2: the map (#131)

- **What it does.** It reads MAP15 from the WAD: every thing (weapons, ammo, health, armour, starts), the doors, and the sectors (the
  map's rooms and steps, each with a floor and a ceiling height). From them it builds a **navigation graph**: two sectors are joined
  when a player can cross the line between them (not a wall flagged impassable, a step up of at most 24 units, room for a player's 56
  units of height; a door counts as open, since a player opens it). Over that graph it finds **A\* paths**, and it says **where a point
  is** (the sector whose outline holds it).
- **Idea.** A graph and shortest paths: the same tools as route planning. A* is Dijkstra with a hint that points at the goal.
- **Analogy.** The building's floor plan, with the doors marked.
- **For real.** Navigation meshes in game engines, route planners, robots that move around a known building.
- **MAP15 in numbers** (read inside the robot's own pod, poc-doom DM45): 98 sectors, 469 lines, 40 things, 1 door (opened from both faces), 8 deathmatch
  starts, all 8 reachable from the first; weapons: shotgun, super shotgun, chaingun, rocket launcher, chainsaw.

![MAP15 of FreeDM: its walls in black, lines between sectors in grey, the doors in red, the navigation graph as dashed blue lines between
sector centres, and the things as dots: weapons in purple, ammo in orange, health in green, armour in blue, starts in black](images/map15-graph.svg)

The picture is drawn by `poc/doom/wadmap.py svg` from FreeDM 0.13.0's MAP15 (BSD-3-Clause, the Freedoom project).

```bash
wadmap.py summary                                   # in the image: /usr/local/bin/wadmap.py, the WAD at /opt/wad/freedm.wad
wadmap.py path --from 1224,264 --to 96,480          # a deathmatch start to the rocket launcher: the sectors on the way
wadmap.py svg --out map15.svg
```

**Limits.** A waypoint is the mean of a sector's line ends, not its true centre; a sector drawn as separate pieces is one node; a
locked door counts as open (no key logic). **Not yet.** The robot does not use the graph to move yet, and "where am I" from its own screen (the automap) is perception, the
next level (#130, v0.13).

## The next levels

| Level | Profile | Milestone |
| :- | :- | :- |
| 3 | perception and tactics: read the HUD and the automap, a state machine or a behaviour tree | v0.13 (#130, #132) |
| 3 | friends and foes: team play, a shared blackboard | v0.14 (#133) |
| 4 | a small detector on CPU | v0.15 (#134) |
| 4-5 | GPU nodes and the benchmark; reinforcement learning and V-JEPA 2 as spikes | v0.16, v0.17 |
| 6 | an LLM that plans a few times a minute | v0.18 |
