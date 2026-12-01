# Capacity: what more CPU and RAM buy

Every feature that needs CPU or memory adds a row here, **measured, not the limits**: the configuration, where it was measured, what it
costs and what it buys. It answers "do I need a bigger machine for this?" for whoever hosts or joins (#143).

How a row is measured: the pod's own cgroup (`/sys/fs/cgroup/cpu.stat`, `usage_usec` twice, 20 s apart), on a running match; memory from
`memory.current`. The host's machine of the week demo (`hostpc`) is an Incus VM with 2 vCPUs and 2.8 GiB.

## The house match (the live page)

| Configuration | CPU | What it buys | Measured |
| :- | :- | :- | :- |
| The Odamex server (`doom-server`) | 34m | the match | 2026-12-01, hostpc |
| A spectator, Odamex uncapped | 298m (its whole limit) | one view on /live | 2026-12-01, hostpc |
| A spectator, `+vid_maxfps 35` | 72m | the same view: nobody sees more than 35 frames a second of it (Doom's own tic rate) | 2026-12-01, hostpc |
| A spectator, `+vid_maxfps 10` or `4` | 73-77m | nothing more: the floor is the game's network and the virtual screen | 2026-12-01, hostpc |
| A robot (`pattern`), uncapped | ~200m | a player in the match | 2026-12-01, hostpc |

Since #143's first change every Odamex client (spectators, robots, a player's own game) runs with `+vid_maxfps 35`.

The house's quota (`house_quota_*` of pool.yaml, defaults in `poc/watcher.py`): 2000m of CPU limits and 1536 MiB. Server, two robots and
one spectator take 1400m and 1280 MiB of limits.

## Still to measure

- Views per player on /live (#120): how many spectators fit on a 2-vCPU host machine.
- Robot brains (#128): each profile's CPU per robot (`reflex` at a few frames a second, the detector, V-JEPA 2 on CPU and RAM) and what a
  GPU node changes (#139, #142).
- A warning from `mesh host house start` when the house's quota is larger than what the host's machine can give.
