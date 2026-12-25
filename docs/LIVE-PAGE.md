# The live page: watch a match on the public site, and join to play

Status: **built and on the air since v0.7.0** (RFC of [#113](https://github.com/villadalmine/k8s-lan-party/issues/113), milestone v0.7.0).
The owner asked on 2026-11-25 for a page on the project's public domain that shows a match live, with an option to jump in and play, and on
2026-11-26 for the work to go on until v0.7 is done. Each decision below (L1-L8) takes the recommended option of #113; a row changes only if
the owner says so. It builds on the public page ([PUBLIC-PAGE.md](PUBLIC-PAGE.md)) and on the consoles of v0.6.0
([CONSOLE-MODES.md](CONSOLE-MODES.md)), and changes none of their decisions unless a row says so.

## What was asked

1. a page on the public domain, next to the public page, that shows a match **live**, for anyone, without joining;
2. a **"join and play"** option on it;
3. only if it violates nothing (the v0.6.0 RFC's threat 12 said: no new public surface; this RFC is where that surface is decided).

## The short answer

| Asked | Violates something? | The shape proposed |
| :--- | :--- | :--- |
| A live view for anyone | **Not if** only the host's own match is shown, every player in it knows it is broadcast, and the frames leave from the host's own machine, outbound | the **house match**: a game the host runs on its own machine (`house`, a namespace of the host like `watch-host`), robots and the players who join it; the host's spectator of it; a **streamer** on the host that pushes its frames to the page, outbound only, like the puller |
| Join and play | **No**, by the designed path: the visitor asks on the page, joins with their own machine, and plays from their own console (#102) | the button opens the page's ask flow; the house **offers** a party to every admitted player and the player **accepts** it with one click in their console (both consents, as always); then **Play** |
| Play without installing anything | **Yes**: a public input path into the host's lab and anonymous workloads on the host's machines | **out** (L7) |

## L1: what is shown - only the house match

The page shows one match: the **house match**, a game server the host runs in the namespace `house` (labelled `edge-mesh/house=host`, made
by `mesh host house init`, like `watch-host` in D6: restricted, its own quota, default-deny, no credential but the host's, its pods on an
`own` node that is never the control plane). Robots play it so there is always something to see. A player's own server is **never** shown:
nobody is broadcast who did not choose to play in the house.

Players who join the house match are broadcast, and they are told so **before** they consent: the house's party offer, the player console's
card and the live page all say "this match is broadcast on the public page". Leaving the party leaves the broadcast.

## L2: where the frames come from - the host's spectator, through the host's own machine

The frames are those of a spectator of the house match, a pod in `house` on the host's own machine (the same client as D7's spectators). A
player's node never sends anything to the public site.

## L3: how the frames reach the page - a streamer on the host, outbound only

`poc/page/streamer.py` runs on the host (a systemd unit, like the puller). It reads the spectators' frames the way the host console does
(`watcher.Tap`: one `kubectl exec -i` per spectator, the pod's secret on stdin) and **pushes** them to the page: `POST
/api/v1/live/frame?view=N` with a bearer token of its own (the **stream token**: not the puller's, so one leaked token gives one power), a
JPEG body of at most 256 KiB, at most 2 a second for each view.

**Views (#120).** The house runs one spectator per player it shows: `doom-watch-house` follows `robot-a` (view 0), `doom-watch-house-b`
follows `robot-b` (view 1), each under its own in-game name (`watch-host`, `watch-host-b`) so the server announces each. The streamer
reads which views there are, and whom each follows, from the pods themselves every 10 seconds, and sends that player's **in-game name**
with each frame (`X-Live-View-Name`; the page takes only `a-z`, digits and `-`, 2 to 20 characters). Never an account, a node or an
address: the in-game name is what everyone in the match already sees. At most 4 views (`live_max_views`).

**A view per player (#120).** Views 2 and 3 (`doom-watch-house-c`, `-d`) are the players' own: every tick (and `mesh host house start`
and `open`/`close`) the host asks `party.py house-views` who plays in the house now (both halves of the party active, a good nickname, and, when its server answers, the player's own pod playing under that nickname now, #148)
and gives each a spectator that follows their **nickname**; a player who left, was closed out or changed nickname loses theirs at the same
tick. Two, because the server holds 4 players and the robots are two. Only a player who accepted the house is ever shown: a spectator
in those slots exists only for a nickname `house-views` names, and the streamer takes a view 2 or 3 only when it follows a nickname
(never `robot-*`, `watch-*` or a reserved name), views 0 and 1 only when they follow a robot. A player's **own** game is never on the
page (L1). The page never connects to the host: no port is opened anywhere, as for the puller. With panic on (or the
host's status unreadable) the streamer stops sending and tells the page `offline` at its next check (every 10 seconds); the page's own operator switch (`page-server.sh close`) takes `/live` offline at once.

## L4: what the page keeps and serves

The page keeps **the last frame of each view only, in memory**: never on disk, never a history. It serves:

| Endpoint | Who | Answer |
| :--- | :--- | :--- |
| `GET /live` | anyone | the live page (HTML, the page's CSP, no inline script) |
| `GET /api/v1/live` | anyone | `live` (true/false), `since`, `players` (the count the streamer reports), `viewers` (an estimate), `views` (`[{"view": 0, "name": "robot-a"}, ...]`: the views on the air, each with the in-game name it follows) |
| `GET /api/v1/live/frame?view=N` | anyone | view N's last JPEG (`Cache-Control: no-store`; no `view` is view 0), 404 `offline` when that view is not on the air, 400 past `live_max_views` |
| `POST /api/v1/live/frame?view=N` | the streamer (`Authorization: Bearer <stream token>`, `X-Live-View-Name`) | 204; 400 not a JPEG, too large, a bad view or name, 401, 413, 429 |
| `POST /api/v1/live/offline` | the streamer | 204: the page shows "offline" at once |

A view with no frame for 15 seconds leaves the list (its spectator stopped); `offline` when no view has one. There is **no input path** from a visitor: the live page has no form and the API takes no
visitor body for it.

## L5: limits - viewers, rate, bandwidth

A frame is about 8-10 KB (320x200 JPEG). The page shows 2 frames a second of each view, so with N views on the air a viewer costs about
20·N KB/s. Limits: 4 frame requests a second per origin for each view on the air (the grid reads every view; the page's own per-origin
limiter: an IPv6 /64 is one origin), and **at most 120 frame answers a second in total**, whatever the views (about 1.2 MB/s from the
VPS): about 60 viewers with one view, 30 with two, 15 with four. Past it a 429 with `Retry-After` and the page says "too many viewers,
try again". The stream token's POSTs: at most 8 a second (2 for each of 4 views).

## L6: where it lives - a path of the public page's server

`https://<the public page>/live`: the same server, the same TLS (Caddy), the same security headers and the same deploy
(`page-server.sh`), linked from the public page and from What's new. A subdomain would add a certificate and a site for nothing. The page
server keeps holding no credential of the cluster: it keeps the SHA-256 of the stream token, like the puller's.

## L7: what is out

- **Playing without installing** (#113's option 2): anonymous game clients on the host's machines, a stranger's own game streamed. Still
  out. What came instead, narrower, is driving one of the house's robots ("Drive a robot (#122)" below): no new client, only a held set of
  keys from a fixed list, to a robot that is already playing.
- **Sound.** As in v0.6.0.
- **A player's own server on the live page.** Never (L1).
- **Publishing the consoles** (#116): after v0.7.

## L8: join and play - the house offers, the player accepts

The live page's **Join and play** button leads to the public page's ask flow (`/#ask`), with a line that says what follows: ask, collect the
bundle, `edge-mesh join`, open `edge-mesh console`, accept the house's party, press **Play**. On the host, `mesh host house open` makes the
house **offer** a party to every admitted player: the host writes the house's consent (`party-<player>` in `house`), and every reconcile (the
tick runs one) keeps doing it for each new admission; `mesh host house close` withdraws the offers, which also closes the parties of whoever
was in. A player cannot read the `house` namespace, so the console cannot show the offer itself: it shows a fixed **The house match**
section that says the match is broadcast, with a nickname field and **Join the house match (broadcast)** (`party accept house --nick <nickname>`) and **Leave the house match**;
the player's own consent then reads `waiting: the host has no house match yet`, `waiting for house to accept` (the house is closed) or
`active`, and once active the game is in *Games I can join* with **Play**. The rule of every party holds: nothing opens without the
player's own consent. `house` is a reserved name (admission, `mesh host invite`, the consoles), like `watch-host`.

**A nickname, never the player name (#120).** The house match is broadcast, so a player accepts it under a **nickname** of their own:
`edge-mesh party accept house --nick <nickname>`, or the console's field next to **Join the house match**. The nickname is an in-game name
(`a-z`, digits and `-`, 2 to 15, starting with a letter: Odamex keeps 15 characters of a name), never their player name and never `robot-*`, `watch-*` or a reserved name; the CLI
and the console refuse the accept without one, and the consent (`party-house` in the player's namespace) records it as `data.nick`. The
accept text says what is shown: the nickname and **a view through the player's eyes** on `/live`. **Play** in the house runs the game
client under that nickname (`cl_name`), read from the player's own consent, so the house's server, its log, the scoreboard and the
broadcast never carry the player name. An accept from before #120 has no nickname: Play refuses it until the player accepts again.
**Watch** is refused for the house (its spectator would connect as `watch-<player name>`): the house match is watched on `/live`. The
player's own side cannot know other players' names, so the **host** checks what it cannot: at each reconcile a house party opens only
under a nickname that is no player's name and not taken by another player in the house; else the player's consent reads `refused: the
nickname ... is taken` (or `... is a player's name`) and nothing opens. The nickname a player plays under is held for them on the
house's half of the party (annotation `edge-mesh/house-nick`, in the `house` namespace, where no player writes): accepting again with a
nickname in play does not take it over. A nickname is held only while that party is active: a player refused or waiting holds none.
Between two accepts that hold nothing, the older consent wins (its ConfigMap's creation; accepting again keeps it).

**Who plays under which name (#148).** At every reconcile the host asks the house's server itself: `doom-server` reads a console from a
named pipe (`odasrv -confile /tmp/console`, Odamex 12.3.0), which only who can exec into the pod (the host) writes. The host sends
`echo <nonce> begin`, `playerlist`, `echo <nonce> end` and reads the answer between its own markers in the log (a chat line starts with
`<CHAT>`, so a player cannot forge one): each client's id, name and address, mapped to the namespace of the pod with that address. A
player plays under their nickname, or the name Odamex gives a reconnect of theirs while the old connection is still held (`eagle-eye2`),
from one pod; a numbered name that is another player's nickname or a player's name is never theirs, nor a nickname still waiting or
refused. A client from their namespace under any other name (a robot's, their player name, another player's nickname, which Odamex
turns into `eagle-eye2`), or clients from two of their pods, close their house party (`closed: you played in the house match as ..., not
as your nickname ...; accept again to play`) and the host kicks those clients from the server at once; a client from a namespace with no
house party is kicked too. With the answer, a player's view is made only while their own pod plays under their nickname (not as a spectator), so with more
players than views the views go to those playing. A server that does not answer (an image before #148) enforces nothing, says so in the
reconcile's output, and the views follow v0.9's rule. Enforcement is at the next reconcile: until then the client plays. The server holds
8 clients (4 players, 4 views): a reconnect that the server still holds (up to 65 s) may find it full.

## The robots' brains (#121)

The house's two robots play with a **brain**: `poc/doom/brain.py`, in the Doom image, one loop per robot. Each tick (5 a second) it reads a
frame of the robot's own screen (its Xvfb's own memory file, 320x200, never sent anywhere), decides, and presses keys (xdotool). It is the first
rung of the robot brains ladder (#128): every later level changes only its decision.

| Brain | What it does |
| :--- | :--- |
| `reflex` | it looks at its screen: pressed forward and the picture barely changed, it is at a wall and turns; a player's green near the middle of the view, it turns toward it and fires (centred: fires); the view turns redder at once (a hit), it strafes firing; dead (the red death screen), it presses Use, the only key that respawns (before the server's own 3 s); otherwise it runs forward, sweeping now and then |
| `tactical` (#132; robot-a plays it on `normal` by default) | on top of reflex's screen, it reads its own status bar (#130: health, ammo, the weapon, frags) and runs a state machine: explore, fight, search (an enemy just lost: it turns to the side it was last seen), flee (health under 30 in danger: it backs away sidestepping), dead (Use). Its weapon is chosen by a score (ammo, the target's distance, safety), and it **never fires a rocket at a wall or at a point-blank target** (switching to the shotgun, the chaingun or the pistol): reflex's rockets at the walls next to it are what killed it most |
| `team` (#133) | `tactical` in a team match: it tells a teammate from a foe by colour, never fires at or through one, follows a teammate for a while and then splits the map, and calls "enemy here" or "need help" on the game's own team chat |
| `detector` (#134; robot-b plays it on `hard` by default since v0.16) | `tactical` with other eyes: a small neural network, on the pod's CPU, finds players, bodies, weapons, items and doors on the robot's own screen, whatever colour a player wears (its game does not paint foes magenta for it) |
| `strategist` (#138; only when the host asks for it) | `tactical`, and every few seconds a language model says what to do next: go somewhere, hunt, hold or retreat. It asks through the house's gateway with a key of its own ([AI-GATEWAY.md](AI-GATEWAY.md)); without one it plays as `tactical`. Whether it plays better is not measured yet ([ROBOT-BRAINS.md](ROBOT-BRAINS.md)) |
| `pattern` | the fixed patterns the robots played before #121: spin firing, run a little (a, b, c) |
| `random` | a random key set every 3 ticks |

**A team match (#133).** `mesh host house mode team` (then `house stop` and `house start`: nobody's game is cut without the host saying so)
makes the house's match a team deathmatch, friendly fire on: robot-a and robot-b are blue and play `team` (unless the host chose
otherwise), robot-c and robot-d are red and play `tactical`. A player who joins is blue, on the robots' side, unless their own client's
`cl_team` says red; there is room for two. `mesh host house mode dm` goes back. The live page shows robot-a and robot-b as before.

**Choosing (#129).** `poc/brains.yaml` names the profiles (level, perception, decision, frames a second) and which robot plays which;
`poc/brains.py check` reads it strictly (an unknown key, a profile the brain does not run yet, a robot that is not the house's, or a level
that would need a GPU is refused). The host changes a robot's brain without editing the file:

```bash
./mesh host bots                         # ROBOT PROFILE LEVEL POD RUNS NOW F/D LOG F/D FROM
./mesh host bot-profile robot-b reflex   # kept in the game's state; only robot-b starts again with it, robot-a plays on
./mesh host bot-profile robot-a tactical easy   # and how hard it plays (#190): easy, normal or hard (not said: hard)
```

The effective profile is `HOUSE_BRAIN_A` / `HOUSE_BRAIN_B` when set at `mesh host house start` (the lab uses them), else the host's
choice, else the file's. The host console has the same: `GET /api/v1/bots` and the verb `bot-profile` (a click to confirm); the public
panel shows only counts: `house_robots`, `house_robots_seeing` (those whose brain reads its own screen) and `house_robots_easier` (those
set to play easy or normal). Difficulty is for the brains that aim (`tactical`, `team`, `detector`, `strategist`): how soon the robot reacts to a foe, how exact its
aim is, and whether it goes after one it lost. Never its health or damage: every robot plays by the same rules. `NOW F/D` is the current
session's frags and deaths, the server's own count (its playerlist); `LOG F/D` counts the obituaries in the server log's last 2 MB.
The brain's thresholds were set on recorded frames of the house match (`poc/doom/testdata/`); one decision costs about 3 ms
of Python, and its frames are read from its virtual screen's own memory file (#188; ffmpeg only if that file is missing). What it does is in the robot's log, one line per 10-minute session
(`brain reflex: 3000 frames (0 dropped), 41 walls, 12 aims, 3 hits, 0 ticks driven; perceived 600 times (12 ms each): 2 frags, 1 self-kills, ...`;
tactical adds rockets held, weapon switches, flees and searches). Its latest status bar reading is `/tmp/perception.json` in the pod.
A session does not end under its driver (#186): its time up, it goes on until no key came for a minute (the page ends an idle drive then
too), 11 minutes more at most, and only while the game's server still sends (a server gone: it joins again on time); before, the driver saw the robot leave the match and join again, about 12 s. Lab: DM49.
It goes for items and finds its way by the map (#189, `routes.py`): docs/ROBOT-BRAINS.md, "A real rival".
Tests: `poc/test_brain.py` (recorded frames: a corridor, a wall, alive then dead; an enemy in sight is a synthetic frame, the recordings
have none); lab `poc-doom` DM40 (both brains run as asked and robot-a reads its screen; over 5 minutes each robot's CPU and throttling, and the
frags from the server's obituaries: data for docs/CAPACITY.md, never a condition, as robots may or may not meet).

## Drive a robot (#122)

A visitor of `/live` takes one of the house's two robots (`robot-a`, `robot-b`) and plays it with their keys, while everyone watches its
view. It is the page's first public write path, so it is narrow on purpose:

- **What can be sent.** The set of keys held right now, from a fixed list: `up down left right fire use strafe-left strafe-right`. Never
  text, never chat, never the console, never a cluster verb. The page refuses anything else (400); the streamer filters again; the robot's
  brain maps only those names to game keys (`poc/doom/brain.py` `DRIVE_MAP`). A player is never driven: only the two robots.
- **Who.** The browser solves the page's puzzle (the same one-use challenge as a request for a place). That buys a session: a random token
  in a cookie (`HttpOnly`, `Secure`, `SameSite=Strict`, path `/api/v1/live/drive`) that the page's own script cannot read; the page keeps
  only its SHA-256, in memory. The session is bound to the visitor's address (a cookie used from another address: 403). One session per
  address, one driver per robot, 3 sessions per address an hour, and after a session ends the address rests 2 minutes, so the robot goes to
someone else first. Every refusal for the address (one at a time, busy, rest, rate) comes before the puzzle is spent. A POST from another
site is refused (`Origin` checked, and the JSON body needs a CORS preflight anyway). The cookie is `Secure`: a self-hosted page must be
served over https (browsers count only localhost as secure over plain http).
- **How long.** 3 minutes, renewed while keys come (a key in the last 30 s), never past 10 minutes in all; a minute without a key ends it
  (a closed tab frees the robot). "Let go of the robot" ends it at once. A held set older than 1.5 s counts as no keys (the browser repeats
  it every second while held, one update at a time and in order), so a closed tab or a lost network never leaves a key held. At most 20 key
  updates a second.
- **The host decides when.** The streamer pulls the held keys with its stream token (`GET /api/v1/live/drive/state?open=1`) and in the
  same call says whether driving is open: only while the house is open, the live switch is on and there is no panic. Since #172 the page
  **holds the pull open** until the keys change (`wait` and `since`, the version the host last saw; at most 10 s, 8 s asked; half a second
  while keys are held, to keep the robot's file fresh): a key reaches the host as soon as it is pressed, and the pull stays outbound. The
  streamer pulls in its own thread, so a slow pull never holds the frames back. Its checks (panic and the house's state, the spectators, the players' count) run in threads of
  their own too (#180): `mesh host party list` alone took 5.2 s on the week demo, and inside the frame loop, every 2 s while someone
  drove, it froze the driver's picture for 5-7 s. The frame loop takes their latest results; the first frame waits for the first check. The pulls have their own limit (4 a second) and never spend the frames' 8 a second. While someone drives,
  the streamer reads panic and the house's state every 2 seconds (instead of every `--check`) and the local live switch on every tick; when
  one says stop, the robot gets no keys at once and the page hears `open=0`, which ends every session. So a stop reaches the robot within
  about 2 seconds (the live switch: half a second). The streamer's `offline`, the operator closing the page, or no pull for 15 s end every
  session too; a page that answers badly once leaves the keys as written, and the robot drops them 1.5 s later by itself. The page never
  connects to the host (as for the frames, L3).
- **See the map** (#174). A button in Drive a robot shows MAP15 from above: its walls, its door, the paths between rooms a player can take,
  and where the weapons, ammo, health, armour and starts are. It is `wadmap.py svg`'s own drawing (the same file as
  `docs/images/map15-graph.svg`, checked byte for byte), served by the page itself as a static picture: no script in it, nothing from the
  host. While you drive, an orange arrow is your robot: its own game's
  readout, brought back twice a second on the channel that takes the keys (#177), kept 5 s in memory, told to that driver alone.
- **How the keys reach the robot.** The streamer writes the held set into the robot's pod (`/tmp/drive`) through **one long-lived channel
  per driven robot** (#172: one `kubectl exec -i` that stays open, a line of JSON on its stdin per held set, never in a command line; an
  exec per change cost 0.7-1.2 s on the week demo), again every half second while someone drives, with no key held too. A channel that broke is opened again. The brain presses those keys while the file is fresh (under 1.5 s), and its own decision
  otherwise. So a taken robot stands still between two keys and waits for its driver, dead too (Use brings it back); until v0.18 (#209) it played on by itself 1.5 s after
  each key. When the drive ends (let go, or a minute without a key) it plays on its own again, nobody has to undo anything. The host never learns who drives (the
  pull carries the robots' keys only). **Latency** (#172): before, 3-4 s from a key to seeing it (an exec per change, a 0.5 s poll, a far
  VPS, the frames' round trip); poc-doom DM46 measures the key's way from the page to the robot's pod, the target under 500 ms. What is
  left on a far page is its round trip and the frames' (the local player console's path, #102, is the low-latency way to play: 33 ms).
- **What it looks like.** The driven robot's view goes at 4 frames a second while keys are held (the others stay at 2, L5), when at most 3
  views are on the air: 2 + 2 + 4 frames keep within the page's 8 pushes a second.

Endpoints: `GET /api/v1/live/drive` (open or not, the robots, which are busy, the visitor's own session), `POST /api/v1/live/drive`
(`robot`, `challenge`, `nonce`; sets the cookie), `POST /api/v1/live/drive/keys` (`hold`), `/renew`, `/release`; the host's `GET
/api/v1/live/drive/state`. Code: `poc/page/drive.py` (the page's state), `poc/page/streamer.py` (`drive_step`), `poc/doom/brain.py`
(`driven`). Tests: `poc/test_drive.py`, `poc/test_streamer.py` (Drive), `poc/test_brain.py` (Driven), lab `poc-doom` DM41. Rows LV14-LV19.

**Turning it off.** Driving needs nothing to turn on: it follows the house and the live switch. To keep the live page but not the driving,
set `drive_claims_per_origin_hour: 0` in the page's config (`page.yaml`): nobody can start a session.

## On its own, and its switch (#119)

The live page should not need anyone to start it. **`mesh host live auto --url <page>`** (in the foreground: the unit
`poc/page/deploy/emesh-live-auto.service`, which replaces `emesh-live-streamer.service`) checks every 30 s (`LIVE_AUTO_CHECK`):

- **The cluster answers** (`kc get --raw /readyz`): if one of the house's pods (server, two robots, a spectator for each) is missing it runs `mesh host house start`, which
  creates only what is missing. It **never makes or opens a house**: `house init` (once) and `house open` stay the operator's choice, and
  each player's accept stays theirs. With no house it says so and shows nothing.
- **The parties and the players' views (#152).** Then, while the house runs, it runs `mesh host house sync` at every check: the
  parties (a player's `party accept house --nick ...` or `leave`, a close, the in-game name check of #148) and the players' views (#120)
  move within one check, with nobody typing a tick. It prints only what changed (the unit's journal). It is **never the admission
  tick**: no lease ends, no player is expelled, no machine is removed (below). Its party reconcile is the tick's own, for every party
  (a player's own parties open and close too: a side that left, a lease that ended); in the house it may kick a game client (#148).
- **The streamer** runs as its child. It looks at it at each check: a dead one starts again at the next check after a pause of 5 s,
  doubling up to 5 min (short again once one has lived a minute), so within 30 s to 60 s at first. A streamer the page refused (a wrong
  stream token, exit 4) is not started again, and the unit does not restart on it: that needs `page-server.sh stream-token`.
- **It undoes a hand stop.** Under `live auto`, `mesh host live stop` or `mesh host house stop` lasts one check: auto starts them again.
  To keep the match off the air use the switch (below); to keep the house down, stop `live auto` first.
- **The cluster does not answer:** nothing is touched. The streamer gets no frames and the page goes offline by itself after 15 s; when the
  cluster comes back the frames do too.

**The switch.** `mesh host live off` takes the house match off the air and keeps it off, also under `live auto`. It is a file,
`$EMESH_STATE/live.off`, that every streamer reads before each check, whoever started it (a unit, `live start`, `live auto`), so no
streamer stays on the air; it outlives `house down`, and it takes neither the engine's lock nor a place in the console's queue: a long
reap never keeps the match on the air. The page says offline,
while **the match, the players and the demo keep running**: off the air is not down. `mesh host live on` lets it back. In the host
console's API (CONSOLE.md) they are `live-off` (no confirmation: going off the air is always safe) and `live-on` (a plan, then a
confirmation, because players in the house are broadcast), and `GET /api/v1/live` reads the switch and whether the streamer runs. The
host's own bots use exactly these calls ([CONSOLE-BOTS.md](CONSOLE-BOTS.md)). Lab: `poc-doom` DM38; unit tests `poc/test_autolive.py`.

**What runs on its own, and what does not (#152).** Self-hosting, you run up to two loops; the page needs only the first.

| Loop | Runs | What it moves | What it never does |
| :--- | :--- | :--- | :--- |
| `mesh host live auto` (the unit `emesh-live-auto`, every 30 s) | the live page | the house's pods, the streamer, the parties, the players' views, who plays under which name | admit, expel, remove a machine, make or open the house |
| `mesh host auto --once` (your timer, every minute: [HOST-YOUR-OWN.md](HOST-YOUR-OWN.md)) | admission (B1) | burn, approve with auto on, warn, expel leases that ended or (with `idle_kick_seconds`) idle; it also syncs the parties and views | it is optional: without it, places are yours to approve and reap |

An expel kicks the player: their token, their node, their namespace, and `machine_rm` (a machine of the local simulation is its VM,
deleted). So turn on the admission timer only when you want leases to end on their own; the live page does not need it. With both, a
`house sync` and a tick can run in the same minute: each takes the engine's lock (`mesh.lock`), so they run one after the other.

**Install it** (once, as the user that owns the clone): copy `poc/page/deploy/emesh-live-auto.service` to `/etc/systemd/system/`, fill
in the user, the clone, `EMESH_STATE` and the page's address, then `sudo systemctl daemon-reload && sudo systemctl enable --now
emesh-live-auto`; `journalctl -u emesh-live-auto -f` shows each change (a party opened or closed, a view made or removed). Before: the page
(PUBLIC-PAGE.md), its stream token (`page-server.sh stream-token`), and the house made once (`mesh host house init`, then `house open`
when players may be broadcast). Lab: `poc-doom` DM38; unit tests `poc/test_autolive.py`.

**Under the match, the platform.** The same page shows what the proofs of concept under the game are doing now (nodes on the mesh,
encryption, namespaces, parties, admission), each next to its idea: [PANEL.md](PANEL.md).

## Threats and their tests

| # | Threat | Answer | Test |
| :- | :--- | :--- | :--- |
| LV01 | someone pushes frames to the page | the stream token (its hash only on the page); 401 without it | page unit test; lab |
| LV02 | a pushed body is not a picture, or is huge | JPEG checked (SOI/EOI, at most 256 KiB, at most 640x400), else 400/413 | page unit test |
| LV03 | the page stores frames | memory only, the last one of each view (at most 4); nothing under the page's state directory | page unit test |
| LV04 | viewers exhaust the VPS | per-origin and global frame limits (L5) | page unit test |
| LV05 | a player is broadcast without knowing | only the house is shown; its offer, the console card and the live page say so | lab: a player's own server never reaches the page |
| LV06 | the stream keeps going after panic | the streamer stops and sends `offline`; 15 s without a frame is offline anyway | streamer unit test; lab |
| LV07 | a visitor reaches the lab through the live page | to watch, no input but which view to read (`?view=`: a number 0-3, else 400); the one input is driving a robot (LV14-LV19); the page never connects to the host | page unit test (no visitor POST on `/live`, `/api/v1/live`, `/api/v1/live/frame`; `?view=` bounds) |
| LV08 | the house runs on the control plane or holds credentials | `house` like `watch-host`: own node, guard, no credential | lab (as DM28) |
| LV09 | the house's offer opens a party alone | the player must accept; one consent opens nothing | party unit test; lab |
| LV10 | the stream token leaks | it can push pictures only (the puller's endpoints refuse it); rotate: delete the token file, `page-server.sh stream-token` again | page unit test |
| LV11 | a view's caption names more than the game, or carries code (#120) | the caption is the followed player's in-game name, read from the spectator pod's own argument; the page takes only `a-z`, digits and `-` (2-20) and the page script writes it as text; views 0 and 1 follow a house robot only, 2 and 3 a player's nickname only (never a robot's, a spectator's or a reserved name), and the host makes those only for players who accepted | page unit test (bad names); streamer unit test (which name in which view); lab DM35, DM36 |
| LV12 | the broadcast carries a player's name (#120) | the house is accepted only under a nickname that is not the player name; Play in the house plays under it; Watch of the house is refused; the host refuses a nickname that is a player's name or taken, and holds a nickname in play on the house's side; a client of a player's own under another name, or clients from two of their pods, close their house party and are kicked (#148) | `test_edge_mesh.py`, `test_console_player.py`, `test_party.py`; lab DM36 (no accept without a nickname or with the player name; the server log never has `petersen`; carmack's taken nickname refused; `/live` never carries a player name) |
| LV13 | a player is shown who did not accept, or after leaving (#120) | a player's view exists only for a nickname `party.py house-views` names (both halves of the house party active); each tick removes the others, and a view being deleted is not streamed; a client under a nickname not theirs closes that player's party (#148) | `test_party.py` (views of who plays only); lab DM36 (romero never shown; carmack under petersen's nickname: his party and view go, #148), DM37 (close: the players' views go) |
| LV14 | anyone drives, or a script floods sessions (#122) | a solved one-use challenge per session; 3 sessions per address an hour, 2 minutes' rest after one; nothing to drive (closed, off the air, not a robot) is refused before the challenge is spent | `test_drive.py` LV14 |
| LV15 | one visitor takes both robots, or two fight over one (#122) | one session per address, one driver per robot (409) | `test_drive.py` LV15; lab DM41 |
| LV16 | a visitor sends text, a console command or any key (#122) | a list from the 8 names, else 400; the session cookie is HttpOnly, Secure, SameSite=Strict and bound to the address; `Origin` checked; 20 updates a second | `test_drive.py` LV16 |
| LV17 | a key stays held, or a robot stays taken (#122) | a held set older than 1.5 s is none; a 3-minute lease renewed only while active, 10 minutes at most, a minute without a key ends it; release at once | `test_drive.py` LV17; `test_brain.py` Driven |
| LV18 | driving goes on after panic, the live switch off or the house closed (#122) | the host says `open` on each pull, rechecking panic and the house every 2 s while driven (the live switch every tick); `open=0`, `offline`, the operator's close or 15 s without a pull end every session; the pulls never spend the frames' budget | `test_drive.py` LV18; lab DM41 |
| LV19 | the page reaches more than the robots' keys (#122) | the host pulls; the streamer takes only the two robots and the 8 names, writes them on stdin of `kubectl exec`; the page's answer names no visitor | `test_streamer.py` Drive |

## The pieces, in order

1. This RFC (#113).
2. The page: the live endpoints, `/live`, its script and style, the limits; unit tests LV01-LV04, LV07.
3. The streamer and `mesh host live start|stop|status` (the stream token: `page-server.sh stream-token`, which makes it on the host and
   sends only its SHA-256; to rotate it, delete the token file and run it again); the house (`mesh host house
   init|start|stop|open|close|status|frame|down`: its server, two robots `robot-a` and `robot-b`, a spectator following each, and one per player who accepted the house, #120; quota
   `house_quota_*` of pool.yaml, by default 3000m, 2560 MiB, 5 GiB of ephemeral storage, 10 pods (#120: a spectator per robot and per player in the house); `house start` applies it to a house made
   before) and the offer in every party reconcile; unit tests LV06, LV09, LV10.
   Odamex's `+spy` follows a player on connecting, not when that player leaves and comes back, and the robots reconnect every 10 minutes:
   from #120 the spectator connects again each time its player joins, the first time too (`+spy` should follow a first join, and at the
   upgrade to v0.14 one spectator of two did not), trying again after a pause if the server still holds the old connection; the virtual screen
   and the frame stream stay up (`poc/test_watch_client.py`, and poc-doom DM34 removes robot-a's pod and sees the camera follow it again).
   Before, the week demo's camera followed `robot-a` once and then stood on one spot for days.
   **Upgrading the house** (a new version changes the image's name; `house start` only makes what is missing and names the pods of an
   older image): the pods never pull, so first build the tarball (`poc/doom/build.sh` prints its path last), copy it to the house's node
   and import it there (`sudo k3s ctr -n k8s.io images import <tarball>`, as poc-doom does), then `mesh host house stop && mesh host house
   start`. Players in the house reconnect. A server of an older image may hold only 4 clients (#120: two robots and their spectators fill
   it). With the match under Agones ([AGONES.md](AGONES.md), an option of the host's) `house start` alone is enough: the new version waits
   until nobody plays, and the robots and views follow it (`live auto` does it, or the next `house start`).
4. The player console: the house match section (Join, Leave) and the house's game card with Play.
5. `make poc-live` on Incus: a page server, the host, the house with robots, the streamer; a visitor sees changing frames; panic makes it
   offline; a visitor joins, accepts the house and plays (LV05, LV08 on the lab).
6. Deploy on the public server, What's new v0.7.0, the release.

## Decisions

| # | Decision | Default taken |
| :- | :--- | :--- |
| L1 | what is shown | the house match only |
| L2 | the frames' origin | the host's spectator, on the host's own machine |
| L3 | the path to the page | a streamer on the host, outbound, its own token |
| L4 | what the page keeps | the last frame of each view (at most 4), in memory |
| L5 | limits | 2 fps a view; 4/s per origin a view; 120 frames/s in total |
| L6 | where | `/live` on the public page's server |
| L7 | out | playing without installing; sound; a player's own server; publishing the consoles (#116) |
| L8 | join and play | the house offers, the player accepts in their console, then Play |
