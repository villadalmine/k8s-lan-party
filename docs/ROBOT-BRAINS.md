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

- **What it does.** Five times a second it reads a frame of its own screen (its virtual screen's own memory file) and decides by rules: the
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
locked door counts as open (no key logic). Where the robot is on it: the next section. This graph is not what moves the robot: since v0.15 `tactical` finds its way on a finer grid made from the same map (`poc/doom/routes.py`).

## Where am I (#177)

- **What it does.** Every robot knows where it stands and which way it faces. Its own game says so: Odamex has a readout, `idmypos`, that any
  player can turn on, and the client prints it in its own log on every frame. The brain reads the log, finds the sector of the map graph it
  stands in, and writes `/tmp/where.json` twice a second. While a visitor drives, the host sends the place on the map's picture and the
  heading with its usual pull, and the page shows an arrow on **See the map**, to that driver only.
- **Idea.** Localisation: a map is only useful once you know where you are on it.
- **Analogy.** The "you are here" arrow of a shopping centre's map.
- **For real.** Warehouse robots, a vacuum cleaner going back to its dock, a car's navigation: position first, then a route.
- **Decided.** The plan was to match the lines of the automap against the map, by picture. The game already prints the exact numbers to the same
  player, so that was dropped: simpler, exact, no CPU, and as fair (the client's own word about its own player, never the server's about
  others). The text is kept off the robot's screen (`show_messages 0`), which its brain looks at.
- **Measured.** poc-doom DM51: 30 s in robot-a's pod, a fresh reading each second, always in a sector of MAP15. DM46: the driver is told
  the position, a visitor without the session is not.

## Level 3a: perception, the status bar (#130)

- **What it does.** Once a second the robot reads its own status bar: ammo in hand, health, armour, frags (negative after a suicide), and
  the four ammo counters with their maximums (bullets, shells, rockets, cells), so it knows the weapon in hand when its ammo is unique.
  Each digit is matched against the **font in the WAD** (FreeDM's `STTNUM`, `STTMINUS`, `STYSNUM`, coloured by its `PLAYPAL`), at the
  places Doom draws them (320x200, right-aligned at x 44, 90, 138, 221; the counters at 288 and 314). From two reads in a row come the
  **events**: hit, pickup, frag, **self-kill** (frags down: a rocket at a wall next to it), died, respawned. The latest reading goes to
  `/tmp/perception.json` in the pod; the brain's summary line counts the events.
- **Idea.** Template matching: when you know exactly what a symbol looks like and where it is, you compare pixels; no learning needed.
- **Analogy.** Reading a car's dashboard: the speedometer is always in the same place, in the same digits.
- **For real.** Reading meters and displays in factories, licence plates in a fixed font, test automation that checks what a screen
  shows, game bots that read a game's HUD.
- **Measured.** On recorded frames of the week demo every number is read exactly (a digit's mean colour error 6.6-7.8 when right, 12 or
  more when wrong); a read costs about 10-30 ms of CPU, under 3 % of a core at once a second. poc-doom DM47 reads robot-a's own screen
  inside its pod. **Flashes** (found on the week demo, 2026-12-15): Odamex tints the whole screen, status bar included, red on a hit or
  death and gold on a pickup, so an exact colour match failed and a pickup looked like a death. A digit that matches no glyph exactly is
  matched again with the flash taken out (per colour channel a scale and an offset fitted to the glyph, the scale kept within 0.5-1.2);
  90 s of a real robot's screen (180 frames) now read in full, the death screen included.

```bash
perception.py frame                                 # in the image: one frame of this pod's screen, read, as JSON
perception.py file FRAME.rgb.gz --font FONT.json    # a recorded frame
perception.py font --wad freedm.wad --out FONT.json # the glyphs it needs, extracted from a WAD
```

**Limits.** The status bar must be on screen (the death scoreboard and the automap hide it: no reading then); a mod with another font or
another screen size needs its own glyphs and places. Deciding on what it reads is #132.

## Level 3b: tactics (#132)

- **What it does.** The profile `tactical` decides with a **finite state machine** over what it sees and reads: *explore* (run, turn at
  walls without firing), *fight* (a player in sight: aim and fire), *search* (a player just lost: a short memory of the side it was last
  seen, 2 s), *flee* (health under 30 in danger: back away sidestepping), *dead* (Use). The weapon is chosen by **utility**: each weapon
  with ammo gets a score for the moment (rockets best at a far target, worst at a close one, at a wall or with nothing in sight), and it
  switches only to leave the rocket launcher or to fight. One rule is safety: **never a rocket at a wall or at a point-blank target**.
- **Idea.** A state machine keeps behaviour readable (one state at a time, clear transitions); utility scoring picks among options by
  weighing the situation instead of hard rules.
- **Analogy.** A goalkeeper: watching, diving, clearing, each with its moment; and choosing to punch or catch the ball by how hard it comes.
- **For real.** Game AI (state machines and utility in most shooters' bots), robots' mission controllers, elevator and traffic-light
  controllers.
- **Measured.** poc-doom DM48: robot-b on tactical and robot-a on reflex for 5 minutes in the same match, judged by the server's own
  obituaries (never an input to a brain): rocket suicides ("should have stood back") and frags of each; tactical must read its status
  bar and kill itself with its rockets no more often than reflex (one unlucky splash allowed). On the week demo reflex's robots
  killed themselves with their rockets 215 times in a day.

**Paced by the clock (#183).** In a pod's first session ffmpeg handed the brain frames about 4 times faster than asked
(11979 frames in 600 s instead of ~3000): two frames in a row were the same picture, "forward did not move it" read as a wall every
tick, and every turn and memory counted in ticks was 4 times shorter. Tactical stood turning at walls (0 aims in the lab). The brain
now decides at most 5 times a second by the clock and drops the extra frames; DM48 also requires that tactical plays (aims or searches).

## Level 3c: friends and foes (#133)

- **What it does.** In a team match (`mesh host house mode team`) the profile `team` plays as `tactical` and knows its side. The robot's
  client draws teammates in magenta and foes in green (an option every Odamex player has), so one look tells them apart. It **never
  fires with a teammate in the line of fire** (48 pixels each side, the super shotgun's spread; and for a second after one was there), nor
  a rocket with one in sight: it steps aside for a clear shot. With nobody to fight it follows a teammate for 10 s, then goes its own
  way, so two robots split the map. The **shared blackboard is the game's own team chat**: "enemy here" and "need help", a key each, at
  most one every 5 s; whoever hears it goes to the teammate in sight or looks around. People on the team read the same lines, and may say
  them too; the other team never sees them. No new network path between the robots.
- **Idea.** Cooperation from three simple rules (do no harm, stay near, tell the others) and a shared, small vocabulary.
- **Analogy.** Two firefighters in smoke: never spray where your partner stands, keep them in sight, shout what you find.
- **For real.** Warehouse robots that yield to each other, drone teams, any fleet with a "who saw what" channel; and interlocks: a rule that
  can only hold an action back.
- **Measured** on 2026-12-22 on v0.15's code, 8 matches of 5 minutes, two `team` against two `tactical`, friendly fire on, by the server's
  obituaries: the `team` side killed 13 teammates and 213 foes, the `tactical` side 25 teammates and 249 foes. So it hurts its own side about half as often, and
  it is not harmless. v0.14's lab match had none, but the four robots killed 6 foes in it, not 58 as here: too few to show it.
- **Tried and left out.** Remembering for 2 s the direction a teammate was seen in, holding the fire for one anywhere on the turn to the foe,
  and seeing one far away by a single pixel: 8 teammates killed in 6 matches against 13 in 8, with fewer foes killed (20 a match against 27). No gain shown.
  The looks before each of the 8 shots say why: in most, the teammate was behind the foe or not yet in view when it fired.

**Limits.** It tells a side by colour, so a teammate hidden behind a wall or a foe is unknown to it. A call says what, not where:
each robot knows its own place (#177) but does not tell it. **Against `tactical` it did not win more** (8 matches of robots, 13 minutes, before
the last fixes: 9 frags to 10; the 8 above: 213 to 249): what it
brings so far is hurting its own side less.

**Not yet.** A call that says where (#194). GOAP (F.E.A.R.'s planner) on the same inputs was tried in v0.18 and left out: "Another way to decide", below (#178).

## The benchmark: which brain plays better (#187)

- **What it does.** `poc/doom/bench.py tactical reflex` plays one brain against another in many short matches, several at once, with podman or
  docker and the Doom image: no cluster. Each match is a server and two robots with this checkout's scripts, so a change is measured before an
  image is built. The numbers are the server's own (its score when a robot leaves, its obituaries), never the robots'.
- **Idea.** An experiment, not an impression: many repetitions, sides that take turns, and the difference per match with its 95 % interval. If
  the interval contains zero it says *no difference shown*.
- **Analogy.** One coin toss says nothing about the coin.
- **For real.** A/B tests, clinical trials, the evaluation of any model before it replaces the one that works.
- **Fair to a busy computer.** A brain that reads the screen and got under 90 % of its frames was starved: that match is listed, not counted.

Measured on 2026-12-22 on `a3ad88b`: 12 matches of 180 s a pair, 2 at once on 8 cores, none starved.

| First | Second | Score, first | Score, second | First minus second, per match | Verdict |
| :- | :- | :- | :- | :- | :- |
| `tactical` | `reflex` | 0.1 | -0.5 | +0.6 ± 0.9 | no difference shown |
| `reflex` | `pattern` | -1.2 | 0.8 | -1.9 ± 1.1 | `pattern` plays better |
| `tactical` | `pattern` | -0.2 | 1.2 | -1.4 ± 0.9 | `pattern` plays better |
| `team` | `tactical` | 1.1 | 0.4 | +0.7 ± 0.9 | no difference shown (alone, `team` is `tactical`) |

**What it said of v0.14's brains: none beat the oldest one** (v0.15's do: "A real rival", below). `pattern` never looks: it turns and walks firing all the time. `reflex` loses to it mostly
by its own rockets (1.7 a match). `tactical` cured that (0.3) and still loses: it aims 27 times a match and kills 0.1. It sees the other
robot and does not hit it. That is the bar for the next steps: aim (#188), items (#189).

**Limits.** Robots against robots, one on one, on one map: not how they play against a person. Four pairs were tried, so one interval in twenty
may mislead.

## A real rival: aim, items, difficulty (#188, #189, #190)

**Aim (#188).** Matches traced look by look showed why a brain that saw its foe did not hit it. Three causes, none of them the one expected (turns too coarse):

- **It was late.** The picture came through ffmpeg 0.4 to 0.6 s old: the robot fired where the foe had been. The brain now reads the file its
  virtual screen keeps its picture in (Xvfb's `-fbdir`): the aim's error went from up to 140° to 1-2°.
- **It aimed at first-aid kits.** Foes were green, and so are some items. Without teams each robot now draws its foes in magenta, a colour
  nothing else on the map has, as any player can. In a team match magenta is the teammate, so that confusion stays there (#134).
- **It fired at the dead.** A shape wider than it is tall, under the horizon, is a body.

With that it only drew with `pattern`: the traces showed the foe in the line of sight and outside the view most of the time. So:

- **It sees far.** Looking at one pixel in sixteen lost a foe from about 300 units; the exact colour is now searched in every pixel, up to 1000.
- **It looks about.** On its way it walks with the movement keys and turns its view to the sides, as a person does.
- **It turns round when hit by nobody in sight.** A wound tints the whole screen, the status bar too; a red wall does not.
- **It knows what is ahead by the map's lines**: a wall within a rocket's blast, or a lower floor where a foe stands under the horizon.

*Analogy:* a goalkeeper watching the match on a delayed broadcast dives well, always late. *For real:* measure the age of the data before
improving what decides on it (sensor latency in robots, stale metrics in an autoscaler).

**Items (#189).** `poc/doom/routes.py` turns the map every player has into a floor of 32-unit cells a player fits in, and finds ways over it. The
robot picks what is worth most for how far it is: a better weapon, health when hurt, armour; with nothing to need, a round of the places where
players appear. Walked over, a thing is forgotten for 40 s. Stuck, it presses Use, then takes another way. A foe that went out of
sight is followed for up to 4 s. In a team, each prefers every second item. *For real:* a warehouse robot: a map, a task list by value and
distance, and a plan for when the aisle is blocked.

**Difficulty (#190).** `easy`, `normal`, `hard` (not said: hard), for the brains that aim: `mesh host bot-profile robot-a tactical easy`.

| | Reacts after a foe is in sight | Aim's error (one sigma) | Goes after a foe it lost |
| :- | :- | :- | :- |
| `easy` | the fifth look with it in sight, in 2 s | 12° | no |
| `normal` | the second look with it in sight, in 2 s | 5° | yes |
| `hard` | at once | none added | yes |

Never health or damage: every robot plays by the rules of everybody.

**Tried and left out.** A second look halfway between two decisions (−0.5 ± 0.9 a match) and a sidestep while fighting (with the second look,
+0.1 ± 0.6): no difference shown in 12 matches each, so the code is not here.

**Measured** on 2026-12-22 on `f7323ac`, matches of 180 s, 3 at once on 8 cores:

| First | Second | Matches | Kills a match, first | Kills a match, second | First minus second (score) | Verdict |
| :- | :- | -: | -: | -: | -: | :- |
| `tactical` | `pattern` | 24 | 4.4 | 0.6 | +4.1 ± 0.9 | `tactical` plays better |
| `tactical` | `tactical` of v0.14 | 12 | 4.7 | 0.2 | +4.6 ± 1.1 | the new one plays better |
| `tactical` hard | `tactical` normal | 12 | 15.1 | 10.5 | +4.6 ± 4.3 | hard plays better, by a wide interval |
| `tactical` normal | `tactical` easy | 12 | 16.7 | 4.4 | +12.2 ± 3.6 | normal plays better |

In v0.14 `tactical` lost to `pattern` by 1.4. It costs about 100 ms of CPU a second, `pattern` 18. So the house now plays `tactical` on both robots,
robot-a on `normal` and robot-b on `hard` (`poc/brains.yaml`; the host changes either with `mesh host bot-profile`).

**Limits.** Robots against robots, one on one, on one map. Nobody has yet measured them against people, so whether `normal` is a fair rival for a
person is a guess.

## Level 4: a small detector on CPU (#134)

- **What it does.** The profile `detector` is `tactical` with other eyes. A small neural network looks at the robot's screen and says what is on
  it and where: a player, a body, a weapon, an item, a door, each with its box. The robot aims at the biggest player in sight.
- **Why.** `tactical` finds a foe because its own game paints every foe magenta. That is a colour rule: it needs the paint. The detector knows a
  player by its shape, in whatever colour they play, and tells a body from somebody standing.
- **Idea.** A convolutional network of about 167,000 parameters. For each cell of 4 x 4 pixels it gives a score a kind and the distances to the box's
  sides; a thing is the cell that scores higher than its neighbours (the way of CenterNet).
- **Analogy.** The colour rule is finding your friend by their red jacket. The detector knows their figure.
- **For real.** Counting boxes on a belt or people at a door with a small model next to the camera: no GPU, no picture leaves the machine.

**Labels nobody drew.** A robot's own client records its match (Odamex's demo file). The demo is played twice, tic by tic: once as it was, and once
with a copy of the WAD where each kind of thing has one flat colour. The second picture says to the pixel what is in the first, hidden parts left
out. Two pictures are paired only when their walls match; what lies between two matches is paired too, because a flash (a wound, a
pickup) changes the light of one of them. This is only for training: a robot that plays gets its own screen and nothing else.

```bash
poc/doom/detector/dataset.sh ~/detector-data            # matches, demos, pairs: podman and about two hours
python3 poc/doom/detector/train.py ~/detector-data/pairs poc/doom/detector/detector.onnx --sample poc/doom/testdata/detector-held.xz
```

The second needs `torch`, `numpy` and `onnx`; the pods need none of them, only Debian's `python3-onnxruntime`. New matches are never the same
matches, so a new data set gives a similar model, not the same file. The one in the repository has a card beside it (`detector.json`): its SHA-256, checked before it is
loaded, and what it was measured on. If either is missing or differs, the robot's brain stops with the reason and does not play blind.

**Measured.** On two matches it never learned from, told apart by map: MAP15, where it learned from other matches, and MAP07, a map it had
never seen. The score from which it believes itself, 0.4, was chosen on these same two, so a third would do a little worse.

| | MAP15: right when it says so | MAP15: found | MAP07: right | MAP07: found |
| :- | -: | -: | -: | -: |
| a player | 73 % | 65 % (74 % up to 1000 units) | 61 % | 59 % (79 %) |
| a body | 88 % | 66 % | 87 % | 32 % |
| a weapon | 86 % | 56 % | 73 % | 51 % |
| an item | 91 % | 70 % | 53 % | 41 % |
| a door | 87 % | 51 % | 55 % | 33 % |

**It plays better than `tactical`:** +4.1 ± 2.5 points a match in 24 matches of 3 minutes on MAP15 (15.5 to 11.4; it won 19), with the same rules
behind both. The first 12 alone gave +3.8 ± 3.9, which shows nothing: 12 more were played and all 24 count. It costs 140 ms of CPU a second
instead of 99 on the same computer: 6 ms a look, on one thread, five times a second.

**Limits.** Only the player's box is used: the robot still goes for items by the map, not by sight. On a map it never saw it finds less. And as
above, robots against robots.

## Level 5: a policy that learns, tried and left out (#135)

- **The question.** Would a small network that learns by playing move better in a fight than `tactical`'s rules? It chose one of nine moves (forward,
  back, sideways, turns, still); the rules went on aiming, firing and going for items.
- **How.** The house's own `brain.py` for two players in ViZDoom, on the house's map with the house's damage, many matches at once on a CPU. The
  network learned by reinforcement (PPO): a point for a frag, a point less for a death.
- **Analogy.** Learning to dodge by sparring thousands of rounds, with a coach who only says who won.

| 48 matches of 120 s in the simulator, against `tactical` | Points a match |
| :- | -: |
| the network after 25 minutes of training (14,500 decisions) | -0.29 ± 0.70 |
| the network after 90 minutes (67,600 decisions) | -0.10 ± 0.52 |
| a random move in each fight | -0.12 ± 0.43 |
| `tactical` itself, on both sides (what chance alone gives) | +0.56 ± 0.72 |

**No difference shown, so it is not in the game** (D-2026-12-22-2: an idea that shows no gain is left out), and it was not taken to the benchmark in the
real game. Random moves do as well as learned ones: what decides a fight here is who sees first and aims better, as the detector showed.

**Limits.** 67,600 decisions are few: published bots learned from millions. The simulator gives about half the frags of the real game. A network that also
aimed, or learned from a person's recorded play, was not tried: the issue has the recipe to repeat this and go on.

## Another way to decide: a planner, tried and left out (#178)

- **The question.** `tactical` picks a state by fixed rules (flee, fight, search, explore). Would a planner, which picks a goal and looks for the cheapest
  steps to it, play better? The idea is GOAP, from the game F.E.A.R. (2005).
- **How.** Two goals: stay alive when under 50 of health, and frag. Five actions with what they need, what they change and what they cost: shoot, shoot while
  stepping sideways, go after a lost foe, go for health, go for a weapon. A* finds the steps at every look, and the robot does the first one. The aim, the
  trigger and the map are `tactical`'s own.
- **Analogy.** A cook who decides every few seconds from what is in the kitchen, against one who follows the recipe.

**45 matches of 120 s in the simulator: 3.89 points against `tactical`'s 4.22, a difference of -0.33 ± 0.75.** No gain shown, so it is not in the game, and it
was not taken to the real one. 3 more matches did not start and are not counted.

**Limits.** The costs were set once by hand and not tuned. With them the planner seldom chose something else than `tactical` would: it left a fight or a search
for health in 5 % of its looks and for a weapon in 2 %, and it hardly ever stepped sideways (0.1 %). Other costs could make another player.

**The behaviour tree was not written.** With the same states and the same rules it decides the same: another way to write the code, not another player.

**What did win matches** so far: knowing the map and its items (v0.15) and seeing better (v0.16). Three other ways to move or choose in a fight (this one, the
policy that learned, random moves) showed no difference.

## Level 5: a video model, measured and left out (#136)

- **The question.** V-JEPA 2 (Meta, 2025) learned from millions of videos to guess what comes next. Does its view of the last 3 seconds tell a robot more
  than a small model that knows only pictures?
- **How.** Eight films of 4 minutes (two maps, two matches on each, both players), 5 pictures a second, from ViZDoom with `tactical` on both sides. One
  match teaches, the other asks. No model was trained on the game: only a linear rule over what each one gives.
- **The rivals.** DINOv2-small, a picture model 15 times smaller; the pixels alone; and a plain rule, "how long ago was a foe in sight".
- **Analogy.** Asking two people who watched the same three seconds whether somebody is about to come round the corner.

| | the same place in another match, MAP15 / MAP07 | a foe within 2 s (AUC: 0.5 is chance), MAP15 / MAP07 |
| :- | -: | -: |
| pixels | 50 % / 35 % | 0.49 / 0.55 |
| a plain rule: how long ago | | 0.89 / 0.55 |
| DINOv2-small, one picture | **71 % / 52 %** | 0.78 / 0.53 |
| DINOv2-small, the same 16 pictures | | 0.93 / 0.60 |
| V-JEPA 2 ViT-L, 16 pictures | 55 % / 37 % | 0.93 / 0.57 |

| one look | V-JEPA 2 ViT-L (326 M parameters) | DINOv2-small (22 M) |
| :- | -: | -: |
| Tesla P4 | 0.76 s | 0.011 s |
| Quadro M4000 | 1.22 s | 0.017 s |
| CPU, 8 threads of a busy machine | 5.2 s | 0.063 s |

**No gain shown, so it is not in the game.** Against a single picture it looked better (0.93 to 0.78); given the same three seconds, the small model does as
well, and a rule of one line comes close. A robot decides five times a second: even on the GPU, V-JEPA 2 looks a little more than once.

**What it says about GPUs.** None of the robots' eyes needs one: the detector takes 7 ms of CPU. What a GPU may speed up is the language model that talks.

**Limits.** Two maps and 370 questions; the intervals of the second map are wide (0.47 to 0.65). Only the ViT-L size, without tuning it to the game. Planning
toward a goal picture, its other use, was not tried. On these old cards 16-bit numbers are a trap: the same model took 4.2 s instead of 0.76.

## Level 6: a strategist, a language model that plans (#138)

- **What it does.** The profile `strategist` is `tactical` with somebody who thinks for it. Every 6 seconds a small program in the robot's pod
  (`plan.py`) tells a language model, in some 250 tokens (estimated), what the player knows: health, weapon, ammunition, when it last saw a foe and the nearest
  places. The model answers with one order: `go` to a place, `hunt`, `hold` or `retreat`. The reflexes aim, shoot and dodge as always.
- **Idea.** A slow planner over a fast controller. The game moves 35 times a second and a model answers in about one, so it can say what, never how.
- **Analogy.** A rally co-driver: they read the road ahead aloud, and never touch the wheel.
- **For real.** Robots and vehicles with a language model above their own control loop.
- **Off unless the host asks for it.** It needs the house's gateway and a key for that robot ([AI-GATEWAY.md](AI-GATEWAY.md)), so it has a budget:

```bash
mesh host llm key robot-b --names plan
mesh host bot-profile robot-b strategist        # or `strategist easy`
```

**What a wrong answer can do: nothing.** Only an order of the list, to a place that exists, for 2 to 30 seconds, is written; the rest is dropped.
An answer older than 4 seconds, or one that comes after the player died, is dropped too. With no gateway, no key or no budget left the robot plays as
`tactical`, and asks again after half a minute.

**Nobody in the game can talk to it.** What the model reads has no name and no chat line of another player. While a visitor of the live page or a person drives the robot, it asks nothing.

**Measured so far:** that it works, with a stand-in for the model (`poc-doom` DM56). **Not measured yet:** whether it plays better than `tactical`, how long a real model
takes, and what a match costs. With an AI agent that gave the same four orders from outside the game, 12 matches showed no difference against the brain alone
([AGENTS.md](AGENTS.md)), so do not expect a better player. This measures it, with a model's server the containers can reach:

```bash
LLM_URL=http://<address>/v1 LLM_KEY=<key> poc/doom/bench.py strategist tactical --matches 24
```

**Short live trials across model tiers (2026-12-26, walking on MAP15, `seat.py`):** before a full 24-match `bench.py` run, five models spanning local 7B GPU to frontier cloud were tested in 45 s matches against `tactical:normal` (plus one 60 s agent-vs-agent match), sending the same four orders through an OpenAI-compatible gateway:

| Tier / backend | Model | Mode | Valid orders | Median latency | Frags / deaths | Session cost |
| :--- | :--- | :--- | ---: | ---: | :---: | ---: |
| Frontier cloud | `openai/gpt-6.1-terra` | tools | 10/10 (100 %) | 1.47 s | 5 / 0 | $0.0107 |
| Mid-tier cloud | `anthropic/claude-haiku-5.5` | tools | 7/11 (64 %) | 1.61 s | 2 / 0 | $0.0030 |
| Mid-tier cloud | `google/gemini-3.8-flash` | tools | 3/7 (43 %) | 3.07 s | 2 / 1 | — |
| Fast cheap cloud | `deepseek/deepseek-v4.1-flash-1214` | tools | 5/9 (56 %) | 1.84 s | 6 / 0 | $0.0007 |
| Local GPU (Tesla P4) | `qwen2.5-7b` | JSON | 9/9 (100 %) | 1.70 s | 3 / 1 | $0.00 |
| 60 s 1v1 duel | `gpt-6.1-terra` vs `gemini-3.8-flash` | tools | 12/12 (100 %) vs 5/11 | 1.08 s / 3.29 s | 3 vs 6 | $0.0122 |

*Limits:* single 45–60 s matches are too short to rank playing strength (frags have wide variance); the initial run used `tool_choice: auto`, so mid-tier/fast models answered several turns in prose instead of a tool call. The practical finding matches `plan.py`'s design: plain JSON mode lets even a small local 7B GPU reach 100 % valid tactical orders in ~1.7 s because `tactical` carries the 35 FPS fight.

**Why `plan` and `talk` need different model classes.** Because `plan.py` drops non-streaming JSON replies older than 4 s, a slow local NPU (~5 s median) cannot reliably answer `plan`, whereas `poc/talk.py` (which runs on the host via `mesh host talk on --url`) streams replies with client-side concurrency 1, a 10 s cutoff, and silent drop of upstream `429`/`503` responses. Keeping `plan` wired to `mesh host llm` (mapped to a fast GPU or cloud model) while `talk` keeps its own host-side endpoint—and reserving `talk` and `see` as separate logical names in `poc/llm.yaml`—lets both classes coexist without touching robot pods ([AI-GATEWAY.md](AI-GATEWAY.md)).

## The robots talk (#201)

- **What it does.** A robot says a line on the game's chat when it kills or dies, and answers a player who speaks to it by name
  (`robot-a hello`). In the player's tab, which types no text, the keys 8 and 9 greet robot-a and robot-b with a fixed line. Each has a character of its own, one sentence in `poc/talk.yaml`.
- **Why.** A match against somebody who answers is more fun. It is not an intelligence for the fight: a language model takes seconds, a fight does not wait.
- **Idea.** The host listens to its own game server's log, gives a language model the fact and the character, and says the answer through the server's
  console. The model is any behind an OpenAI-compatible address, the host's choice. It is off until the host names one.
- **Analogy.** A commentator who also plays: they talk about what they saw, and never touch the controls.
- **For real.** An assistant that puts words to an event another system detected: the event is the fact, the model only writes.

```bash
./mesh host talk on --url https://<your model's address>/v1 --model <name> --key-file ~/.talk-key   # the key's file: chmod 600
./mesh host talk try --runs 2     # no game: made-up events; the seconds each line takes, and what is refused
./mesh host talk run              # in the foreground (or your own systemd unit), while the house's match runs
./mesh host talk gore robot-b     # robot-b insults, and takes itself for a person; `gore none`: nobody (as it comes)
./mesh host talk off              # silent; `run` ends by itself
```

**What it may do.** Write a line, nothing else: the model gives no order to a robot. What a player types reaches it as something said, and the line that
comes back is letters, digits and plain marks before it gets to the server's console. A line with a number that is not among the facts, or with a link, is
not said (it knows the number words of Spanish and English, the two languages it takes). The key and the address stay in the game's state on the host: not in a pod, the page or a log, which has counts only.
**Gore, robot by robot.** `mesh host talk gore robot-b` lets that robot insult its rivals for how they play and tells it that it is a person; the other does not insult. `talk off` ends it too. It counts from
the next line, with the match on. Words against what somebody is (their origin, sex, health) are refused in gore too, by a short list. Everybody in the match reads that chat, and whoever watches `/live` may read it on the screens it shows: tell your players, and mind who watches.
**What players type to a robot goes to that model.** With one on your own network it stays there; with a provider it goes to them: tell your players.

**A small, slow model is enough, if nobody waits for it.** One request at a time and no queue: while one is answered only the newest event waits, and a
player goes before a kill; remarks never use up the answers to players. A line more than 10 seconds late is not said. The answer is read as a stream and dropped at that moment; without a stream, a
small server went on writing an answer nobody wanted, and the next one waited 20 seconds instead of 2.

**Measured** on a 4-billion-parameter model on the NPU of a small ARM board: 20 lines, about 5 seconds each (5.7 the longest), none contrary to its facts
by our reading. Given the score as numbers, the same model had told it wrong in 5 of 10 lines (seven kills became "seven deaths"), so it now gets it in
words: winning, losing, even. The 20 were 10 situations asked twice, and the answers were the same both times: a small sample.

### The same lines on other hardware (#142)

The same model (Qwen3.5 4B) and the same 20 lines, one request at a time. One command per machine:
`LLAMA=/path/to/llama-server poc/talk-bench.sh <model.gguf> [<device>|cpu]`.

| Where | Weights | A line, median | Longest | Said | Against its facts, by our reading |
| :- | :- | -: | -: | -: | -: |
| NPU of a small ARM board (RK3588) | 8 bits | 4.9 s | 5.7 s | 20 of 20 | 0 |
| Quadro M4000 (2015, 8 GB) | 8 bits | 1.2 s | 1.6 s | 20 of 20 | 2: "I win" while losing; "I am not a bot" |
| Tesla P4 (2016, 8 GB) | 8 bits | 0.8 s | 1.1 s | 20 of 20 | 1: "still winning" in an even match |
| Tesla T4 (2018, 16 GB), rented | 8 bits | 0.4 s | 0.6 s | 20 of 20 | 2: fell to its own bomb after a kill; "your own hand killed me" |
| Tesla P4 | 4 bits | 0.8 s | 0.9 s | 19 of 20 | 1: denied its own death |

- **To rent one by the minute** (Google Cloud): `examples/gcp/rent-gpu.sh plan` says the most it can cost; `run --yes-spend` creates it, measures and deletes it.
- **What a GPU buys.** The answer comes 4 to 12 times sooner, so a player gets it while the moment lasts. It does not make it truer.
- **Details made up** (a bomb, a grenade launcher) came with every GPU and are not counted: nothing in the text tells them from a figure of speech.
- **A robot that insults somebody** (on the T4 one called a player stupid) is refused, unless the host put that robot in gore. The insults are a
  short list of words: a rude line without them still passes.
- **A robot may believe it is a person:** one said "no soy un bot". Nobody told it so: the text it gets says "a robot that plays". A language model
  writes what a person would answer there. That is its character, and it is said, in gore or not: every line carries the name of the robot that says it.
- **Not the same program everywhere:** llama.cpp with Vulkan on the M4000 and the P4, with CUDA on the T4, and the board's own server on the NPU.
- **A plain CPU is not in the table:** the two computers at hand were busy with other work, and the number would have been wrong. `poc/talk-bench.sh <model.gguf> cpu` measures it.
- **What the rental cost:** two of about 6 minutes, the first one lost to a fault in our script; at the spot price, a few cents. Nothing was left in the project.
- **Twenty lines are a small sample**: one wrong line more or less does not rank two machines.

**Limits.** On the screen the line comes from `[console]`, with the robot's name in it. The game's letters have no accents. It only reads who killed whom, not
how a fight went. A model can still say something silly or untrue without a number in it: nothing checks that.

### Could a player lend their GPU to another? (#141, a design; not built)

- **Lend the answers, not the card.** The owner's machine runs the model behind an OpenAI-compatible address, and the friend's robot asks it. The friend's pods
  never run on the owner's machine for this, so the golden rule ([DESIGN.md](DESIGN.md) section 4) stays as it is.
- **Consent like a party:** the owner offers, the friend accepts, and a NetworkPolicy opens that one port for that pair only. Either one ends it at once.
- **Limits at the address:** one request at a time for each guest, the owner's robots first, and what is late is dropped, as the talking robots do now.
- **What each one sees.** The guest: only the address. The owner: everything the guest's robot asks, because it is their machine. The guest is told so before
  accepting.
- **Not chosen: other people's pods on the GPU's machine.** The Tesla P4 and T4 cannot be split in hardware (MIG); with time-slicing the pods share the memory with
  no limit between them, and the owner would run a stranger's program next to their graphics driver.
- **Why not now.** No brain in the game needs a GPU. Today a host already names one address for its robots (`mesh host talk on --url`), and it may be a friend's.

## The next levels

| Level | Profile | Milestone |
| :- | :- | :- |
| 3b | tactics: a state machine on what perception reads | v0.13 (#132) |
| 3 | where am I: the game's own readout, placed on the map | v0.14 (#177) |
| 3 | friends and foes: team play, a shared blackboard | v0.14 (#133) |
| 3 | a real rival: a benchmark, aim, going for items by the map, difficulty | v0.15 (#187-#190) |
| 4 | a small detector on CPU | v0.16 (#134) |
| - | the robots talk on the game's chat, in character | v0.17 (#201) |
| 5 | a small policy that learns to move: tried, no gain, left out | v0.17 (#135) |
| - | measured against a person | when a person can play the matches (#198) |
| 4-5 | GPU nodes and the benchmark | v0.18 |
| - | an AI agent, outside the game, gives orders to the `tactical` brain: [AGENTS.md](AGENTS.md) | v0.19 (#210); in a friend's game v0.20 (#211) |
| 6 | a language model that plans a few times a minute, through the house's gateway | v0.22 (#138), an option: not measured against `tactical` yet |
| - | supervisory takeover: tell the agent in plain words to step aside while you drive under a pod control lease, then hand back | v0.23 (#227) |
| - | agents talking to agents over a party (A2A), respecting the human control lease | v0.24 (#217) |
| - | a GPU as a Kubernetes resource (DRA), with answers shared behind the gateway | v0.25 (#218) |
