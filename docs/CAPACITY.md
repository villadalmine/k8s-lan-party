# Capacity: what more CPU and RAM buy

Every feature that needs CPU or memory adds a row here, **measured, not the limits**: the configuration, where it was measured, what it
costs and what it buys. It answers "do I need a bigger machine for this?" for whoever hosts or joins (#143).

How a row is measured: the pod's own cgroup (`/sys/fs/cgroup/cpu.stat`, `usage_usec` twice, 10 to 300 s apart; `throttled_usec` too since
#121: the share of the time the pod waited on its CPU limit), on a running match. Memory
is not measured yet (the pods' memory limits are in the quota paragraph below). Two machines are both called `hostpc`, so each row says
which: **week** is the week demo's host machine (an Incus VM, 2 vCPUs, 2.8 GiB, with the rest of the week demo on the same Dell), **lab**
is poc-doom's (a fresh Incus VM, 2 vCPUs, on the same Dell, during a regression run). The same pod costs differently on each.

## The house match (the live page)

| Configuration | CPU | What it buys | Measured |
| :- | :- | :- | :- |
| The Odamex server (`doom-server`), whole pod | 34m | the match | 2026-12-01, week, 10 s |
| A robot (`pattern`), whole pod, Odamex at its default 60 frames a second | 187-202m | a player in the match | 2026-12-01, week, 10 s |
| The /live spectator (`doom-watch-house`), whole pod (Xvfb, Odamex, the frame stream), default 60 frames a second | 190m | one view on /live | 2026-12-01, week, 10 s |
| The host's spectator (`doom-watch-romero`), whole pod, default 60 frames a second | 298m (its 300m limit) | one view in the host console | before #144, lab, DM29, 20 s |
| The same, `+vid_maxfps 35` | 184m | the same view | 2026-12-01, lab, DM29 on `7d22c30`, 20 s |
| A spectator's Xvfb and Odamex only (a throwaway pod), `+vid_maxfps 0` (no cap) | 298m (its 300m limit) | the same view, drawn as fast as the CPU allows | 2026-12-01, week, 20 s |
| The same, `+vid_maxfps 35` (Doom's own tic rate) | 72m (three runs: 72, 73, 77m) | the same view: every reader takes 12 or fewer frames a second | 2026-12-01, week, 20 s |
| A robot, brain `pattern` (#121: the old fixed keys, no screen read), whole pod, `+vid_maxfps 35` | 138, 140, 142 and 151m (four runs), throttled 0.1 to 1.1% of the time | a player in the match | 2026-12-02 and 12-07, lab, DM40 on `c55bc2d`, `6036417`, `a180d73` and the v0.10.0-poc showcase (`5ce2760`), 300 s each |
| A robot, brain `reflex` (#121: ffmpeg reads its screen at 5 frames a second, Python decides), whole pod, `+vid_maxfps 35` | 156, 157, 162 and 241m (four runs), throttled 0.1 to 2.0% of the time | a robot that sees walls, players and its own death: 10 to 100m more than `pattern` in the same run (four runs are too few to say why one cost 241m) | 2026-12-02 and 12-07, lab, DM40 on `c55bc2d`, `6036417`, `a180d73` and the v0.10.0-poc showcase (`5ce2760`), 300 s each |
| A robot, brain `detector` (#134: `tactical` with a neural network for eyes, one thread, five looks a second), whole pod, `+vid_maxfps 35` | 258m (`reflex` in the same run: 201m). In v0.17's run 268m, throttled 4.5 % of the time; in v0.18's 257m and 5.3 %. About 60 MiB for the model and its runtime, 6 to 7 ms a look | it finds a player whatever their colour, and beats `tactical` by 4.1 ± 2.5 points a match | 2026-12-22 and 23, lab, DM53 on `cd83133`, `56940ee` and `faaab77`, 301 to 302 s each; the memory: a process in the image on a desktop PC |

Odamex 12.3.0 raises any `vid_maxfps` below 35 to 35 (`client/src/v_video.cpp`), so 35 is the lowest cap it has: the runs asked for 10
and 4 ran at 35 (the 73 and 77m above).

Compare a row only with a row of the same machine: on the lab, the cap took a whole spectator pod from 298m to 184m (DM29); on the
week machine, Xvfb and Odamex alone went from 298m to 72m. What the frame stream costs on its own is not measured on either machine yet:
the next thing to measure if views must get cheaper. The week machine's whole pod with the cap is measured once the cap reaches the week
demo.

Since #144 every Odamex client (spectators, robots, a player's own game) runs with `+vid_maxfps 35`; `poc/test_watch_client.py` checks it.

The house's quota (`house_quota_*` of pool.yaml, defaults in `poc/watcher.py`): 3000m of CPU limits, 2560 MiB, 10 pods and 5 GiB of
ephemeral storage. Server, two robots, a spectator for each and one for each of two players (#120) take 2300m, 2048 MiB and 3.5 GiB of
limits, leaving room for one pod's restart; `mesh host house start` applies the quota to a house made before. Each player's view costs
what a spectator costs (the rows above: about 184m on the lab with the cap). Before #120, with one spectator: 1400m and 1280 MiB in a
2000m and 1536 MiB quota. A team match (#133) has two robots more: 800m, 768 MiB and two pods on top of the quota, only while it is the mode.

The Odamex server holds 8 clients since #120 (`sv_maxclients 8`; its default 4 counts spectators too): 4 players and up to 4 views.

## When the host is told "this needs a bigger machine"

`mesh host house start` compares the house's quota (CPU and memory limits) with the allocatable of the nodes the house may run on (trust
own, not the control plane, Ready; summed when there are several). When the quota is larger it says so, one line, and starts anyway:

    house: its quota (3000m of CPU, 2560 MiB) is more than the machine it runs on can give (hostpc: 2000m, 2843 MiB allocatable). It runs
    while the pods use less than their limits; if the match stutters, this is why: a bigger machine, or fewer views (docs/CAPACITY.md has
    what each pod uses)

It never refuses: the quota is limits, and the rows above show the pods using well under them. A 2-vCPU host machine (the lab's and the
week demo's) is told this. To quiet it on purpose, lower `house_quota_cpu_millis` / `house_quota_memory_mib` in pool.yaml to what the
machine has; the house then has less room for a restart's overlap. Code: `poc/watcher.py` `capacity`; tests: `poc/test_watcher.py`
Capacity.

## The match under Agones

Off by default ([AGONES.md](AGONES.md)). Measured on 2026-12-24 in the lab, before the feature was written: a host machine of its own with
2 vCPUs and 4 GiB, Agones 1.63.0 trimmed to its controller and its extensions.

| Configuration | CPU | Memory | What it buys | Measured |
| :- | :- | :- | :- | :- |
| Agones's controller and extensions, no match | 5m | 31 MiB | a match that is replaced when it hangs, and a new version that waits for whoever plays | 2026-12-24, lab, 180 s |
| The whole machine, before and after installing it | 64m, then 73m | 745, then 816 MiB; 262 MiB more of disk | | 2026-12-24, lab, 120 s and 180 s |
| The match's whole pod with a player in it: the server, our hook and Agones's container | 41m | 49 MiB | the match | 2026-12-24, lab, 40 s |

The house's quota gets 600m, 512 MiB and one pod more while Agones is on: the two containers beside the server, and the match that is
ending while the next one starts.

## Still to measure

- The house's whole CPU with four views (two robots, two players) on a 2-vCPU host machine: the week demo once a player joins it.
- Robot brains (#128): a GPU on a machine that joined, in a real game (the model that talks is measured on four kinds of hardware:
  [ROBOT-BRAINS.md](ROBOT-BRAINS.md), "The same lines on other hardware"); `pattern` and `reflex` are measured above. A robot driven from the browser (#122) costs its brain's plus a `kubectl exec` from the
  streamer each time the held keys change or every half second while held: to measure.
