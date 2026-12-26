# k8s-lan-party

**Collaborative Kubernetes labs, like a LAN party: host a game, invite your friends, and everyone runs their study labs on the same virtual network.**

`proof of concept` &nbsp;·&nbsp; public and early: no support promised &nbsp;·&nbsp; Apache-2.0 (placeholder, see [DESIGN](docs/DESIGN.md#11-open-decisions))

**See it now:** [the live match](https://play.cybercirujas.club/live), where robots play Doom inside the cluster and you can drive one from the
browser · [what's new, with recordings](https://play.cybercirujas.club/whats-new) · [ask for a place](https://play.cybercirujas.club)

This is a way to **learn together**, not a compute marketplace and not a token. One person (the **host**) opens a lab cluster,
friends **join with one bundle and one command**, and everyone runs the labs from
[study.cybercirujas.club](https://study.cybercirujas.club) on the same network, even when they are in different houses.
Self-hosted end to end: our own CA, no SaaS.

```mermaid
flowchart LR
  host(["Host: opens a game"]) -->|"invite: one bundle"| a["friend A"]
  host -->|"invite: one bundle"| b["friend B"]
  subgraph lan["virtual LAN (Nebula)"]
    host
    a
    b
  end
  a --> la["study lab"]
  b --> lb["study lab"]
  host --> lh["study lab"]
```

| In a LAN game | Here |
| :--- | :--- |
| a game on a server | a lab cluster the host opens |
| server address and password | one bundle and one command |
| Hamachi / ZeroTier | Nebula, self-hosted |
| a public server with limited slots | admission: 2 places, 1 h each, a waiting list, approved by hand or by an automatic tick the host's timer runs ([ADMISSION.md](docs/ADMISSION.md)); optionally a public page where strangers ask by themselves ([PUBLIC-PAGE.md](docs/PUBLIC-PAGE.md)) |

**The golden rule, in game terms:** *the game runs on your own PC, so you can see what runs on your own PC; keep private things
on your own machine.* Precisely: **what runs on someone else's machine can be seen by its owner**, so placement is by trust.
See [GOLDEN-RULES.md](docs/GOLDEN-RULES.md).

## What you can use today

Honest status: this is a **proof of concept, no support promised**. Golden rule 1 applies to everything below: what runs on
someone else's machine can be seen by its owner.

- **Watch and play, nothing to install:** [the live page](https://play.cybercirujas.club/live) shows the host's Doom match, one view per robot and
  per player who agreed to be seen. A visitor can take over a robot for a while ([LIVE-PAGE.md](docs/LIVE-PAGE.md)).
- **Host your own game and invite friends:** [HOST-YOUR-OWN.md](docs/HOST-YOUR-OWN.md); join one: [JOIN.md](docs/JOIN.md).
- **LAN party mode:** two players who both agree reach each other's game, on one port and nothing else; a Doom deathmatch runs on it
  ([JOIN.md](docs/JOIN.md), `make poc-party`, `make poc-doom`).
- **A console for the host and one for the player:** one API, with the command line and a local web page in front ([CONSOLE.md](docs/CONSOLE.md),
  [CONSOLE-MODES.md](docs/CONSOLE-MODES.md)); a read-only panel of counts for everybody else ([PANEL.md](docs/PANEL.md)).
- **A place for strangers, one at a time:** the optional public page takes requests and hands out sealed bundles ([PUBLIC-PAGE.md](docs/PUBLIC-PAGE.md)).
- **A tested recipe per platform** ([TRY-IT.md](docs/TRY-IT.md)): [Incus VMs](docs/TRY-IT.md#1-incus-vms-a-linux-host),
  [Docker](docs/TRY-IT.md#2-docker-k3s-in-privileged-containers) and [kind](docs/TRY-IT.md#3-kind-the-pod-network-only),
  [WSL2 as a player](docs/TRY-IT.md#4-wsl2-on-windows-as-a-player), [a cloud VM](docs/TRY-IT.md#5-a-cloud-vm-lighthouse-or-player);
  the whole game on AWS with Terraform: [DEMO-AWS.md](docs/DEMO-AWS.md) (`examples/aws`).
- **Learn what you are seeing:** [LEARN.md](docs/LEARN.md) says, for each feature, the platform engineering concept, an analogy, where it is used for real and the tests that prove it.
- **Laboratory only:** the AI gateway (with a fake model, [AI-GATEWAY.md](docs/AI-GATEWAY.md)), BGP against a real router (only a test router was used) ([NETWORKING.md](docs/NETWORKING.md)).

## The robots

The house's robots are the project's second subject: how a program that only sees a screen learns to play, one measured step at a time
([ROBOT-BRAINS.md](docs/ROBOT-BRAINS.md)). Each one is an ordinary pod, and its brain gets what a player gets: the screen, the map and what the game tells its player.

| Release | What the robots gained |
| :--- | :--- |
| v0.10 | a first brain that looks at its own screen; a visitor can drive one from the browser |
| v0.12 | a brain chosen by the host with one command; the map read as a graph |
| v0.13 | they read their own status bar; tactics as a state machine; driving without lag |
| v0.14 | they tell friends from foes, talk on the team chat and know where they stand |
| v0.15 | a real rival: aim, items by the map, three difficulties, and a benchmark that decides what stays |
| v0.16 | eyes that learned: a small neural network on CPU finds players, weapons, items and doors on the screen |
| v0.17 | the robots talk on the game's chat, with a language model the host chooses, and answer a player who greets them |
| v0.18 | what a player's own hardware changes for the robots, measured: a joined machine declares its NVIDIA card, and the model that talks was timed on four kinds of hardware |
| v0.19 | an AI agent commands a player on your own machine and you talk with it, or you play yourself ([how](docs/AGENTS.md)); a robot a visitor takes stands still between two keys |
| v0.20 | your own AI agent, or Hermes or Claude Code, plays in a friend's game from your machine, with no new permission ([how](docs/AGENTS.md#in-a-friends-game)) |
| v0.22 | `strategist`: a language model gives one tactical order every 6 seconds through the house's AI gateway ([AI-GATEWAY.md](docs/AI-GATEWAY.md)), with a key and a budget per robot, while `tactical` reflexes carry the fight |
| v0.23 | step aside, I drive: tell your agent in plain words to yield, drive from its page or the player console under a pod control lease that refuses late orders and spends zero tokens, then hand it back ([how](docs/AGENTS.md)) |

The host picks one with `mesh host bot-profile robot-a tactical normal`, lets them talk with a model of their choice ([how](docs/ROBOT-BRAINS.md#the-robots-talk-201)), and may let
one insult its rivals with `mesh host talk gore robot-b` (nobody does until then). A change to a brain stays only if the benchmark shows it plays better,
or shows it no worse and it fixes something seen.

## Known open items

Live list: `gh issue list --repo villadalmine/k8s-lan-party --state open`; proofs and gaps: [POC-STATUS.md](docs/POC-STATUS.md). No dates are promised.

- [#58](https://github.com/villadalmine/k8s-lan-party/issues/58) a joined node can pre-claim a free mesh IP as its CiliumNode's InternalIP (DESIGN.md 3.3, residual 5).
- [#57](https://github.com/villadalmine/k8s-lan-party/issues/57) between two joined nodes that are not the control plane, host traffic rides Cilium's WireGuard, so the narrowed Nebula firewall does not filter ports there (the kubelet included).
- A joined node can claim any Cilium identity for the traffic it sends (tunnel mode trusts it): mutual auth does not protect against a node's owner (DESIGN.md 3.3).
- [#43](https://github.com/villadalmine/k8s-lan-party/issues/43) host operations: certificates renew in place (v0.11); CA rotation and upgrades are still by hand.
- [#204](https://github.com/villadalmine/k8s-lan-party/issues/204) a machine that joined does not come back by itself after a reboot ([TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)).
- Joining by a signed pull request is built and tested against a local test CA; nobody has done it yet with a real Sigstore identity.
- Low findings are kept in [#20](https://github.com/villadalmine/k8s-lan-party/issues/20) (PoC and scripts) and [#3](https://github.com/villadalmine/k8s-lan-party/issues/3) (docs).

## Documentation, in reading order

1. This README: what it is and the quickest try.
2. [docs/DESIGN.md](docs/DESIGN.md): the design, the layers, who is trusted with what, and the weaknesses measured (each public part lists its threats and their tests in its own page) ([GOLDEN-RULES.md](docs/GOLDEN-RULES.md) has the ten rules on one page).
3. [docs/HOST-YOUR-OWN.md](docs/HOST-YOUR-OWN.md): run your own lighthouse and control plane, create the CAs, invite friends or open a pool, place workloads by trust, revoke.
   Needs [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md): hosts, sizes, kernels, pinned versions, ports.
4. [docs/JOIN.md](docs/JOIN.md): join with one bundle and one command, then verify.
5. [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md): every problem the PoC hit, with symptom, cause, fix and the command that diagnoses it.
6. [docs/POC-STATUS.md](docs/POC-STATUS.md): what is proven and in which environment, the phase-1 gap table, what is still relaxed.
7. [docs/DEMO-AWS.md](docs/DEMO-AWS.md): the whole game on AWS with Terraform (lighthouse, host, an amd64 and an arm64 player, a hard lifetime,
   a teardown that checks nothing is left billing): accessible to anyone with a cloud account, not the most sovereign (AWS owns that hardware).
8. [docs/DEMO.md](docs/DEMO.md): the public demo: what is public, what never is, and how it was put together.
9. [docs/ADMISSION.md](docs/ADMISSION.md): how other people get a place: manual approval with a waiting list and limits, the automatic tick with its panic switch, events and metrics, and the public request page with its threat model.
10. [docs/PUBLIC-PAGE.md](docs/PUBLIC-PAGE.md): the public page, **optional** (only for a pool open to strangers): do you need it, how to run it on your server, the JSON API for browsers, scripts and agents.
11. [docs/LIVE-PAGE.md](docs/LIVE-PAGE.md): the live page: what is shown and what never is, how frames leave the host, joining the house's match, driving a robot.
12. [docs/CONSOLE.md](docs/CONSOLE.md) and [docs/CONSOLE-MODES.md](docs/CONSOLE-MODES.md): the console's API, its roles, and the host's and the player's pages. [docs/CONSOLE-BOTS.md](docs/CONSOLE-BOTS.md): the same API from your own bot. [docs/PANEL.md](docs/PANEL.md): the public counts.
13. [docs/ROBOT-BRAINS.md](docs/ROBOT-BRAINS.md): the robots' brains, level by level, how they talk, and the benchmark. [docs/CAPACITY.md](docs/CAPACITY.md): what each
    part of a match costs in CPU and memory.
14. [docs/AGENTS.md](docs/AGENTS.md): an AI agent plays on your own machine: one command, talk to it, play yourself, seats for other agents.
15. [docs/AGONES.md](docs/AGONES.md): Agones, which teaches Kubernetes what a match is: what it is in plain words, what it gives, what it asks for, how to turn it on and back.
16. [docs/AI-GATEWAY.md](docs/AI-GATEWAY.md): the house's language models behind one door, with a key and a budget for each robot and player.
17. [docs/LEARN.md](docs/LEARN.md): every feature as a lesson.
18. [docs/DECISIONS.md](docs/DECISIONS.md): every decision that shaped the project, who made it, why, and what to check later.
19. [docs/CODEBASE.md](docs/CODEBASE.md): deterministic codebase X-ray (generated from Python AST and `docs/FEATURES.yml`): every runtime module, its imports, features and unit tests.

## Three ways in

**Start here to try it on your own machine: [docs/TRY-IT.md](docs/TRY-IT.md)**, a tested recipe per platform (Incus VMs, Docker, kind, WSL2, a cloud VM, and mixes of them).

### 1. Try it locally (a simulation, about 4 minutes)

You need **Docker and `make`** (Linux, macOS with Docker Desktop, or WSL2). One command brings up a local CA, a lighthouse, a
control plane and two "outside" nodes, joins them, and runs a real study lab (CKA 1.1) on them:

```bash
git clone https://github.com/villadalmine/k8s-lan-party.git && cd k8s-lan-party
make poc-join       # PASS or FAIL per step; about 4 minutes
make poc-down       # remove everything
```

Expected output (the same every run):

```
PASS J01    Nebula: CA, lighthouse and control plane handshake
PASS J02    n1 joined with one bundle and one command, node Ready
PASS J03    n2 joined with one bundle and one command, node Ready
PASS J04    node InternalIP is the Nebula IP
PASS J05    n1 reaches n2 over Nebula
PASS J06    a pod on n2 reaches a pod on n1 across nodes
PASS J07    DNS inside a pod resolves cluster services
PASS J08    MTU: Nebula 1300, pod network 1250, a 1200-byte packet crosses the tunnel
PASS J09    study lab cka/1.1: break leaves the lab broken
PASS J10    study lab cka/1.1: verify says NOT solved yet, as it must
PASS J11    study lab cka/1.1: after the reference fix, verify says solved
PASS J12    the lab pod ran on a joined outside node, not on the control plane
PASS J18    a machine declares its GPU on its own node, the host reads it, and it goes with the card
PASS J13    narrowed Nebula firewall: ICMP and 6443 pass, an unlisted TCP port between hosts is refused
PASS J14    the host lists the players, which burns the used join token: a second machine presenting it is refused
PASS J15    an expired Nebula certificate is rejected
PASS J16    lighthouse unreachable (UDP blocked): the join fails clearly and names the port
PASS J17    revoke in one command: node deleted, cannot reach the lighthouse, does not come back
----
RESULT PASS
```

### 2. Join a game (the real mesh)

You need a **privileged Linux** (a VM, privileged Docker or WSL2), **outbound UDP** to the lighthouse, and the `nebula`
binary (at `/opt/nebula/nebula`) and `k3s` installed. Today the join command is the script [`poc/edge-mesh`](poc/edge-mesh).

1. **Get a bundle.** For now from the host of the game, privately (it holds your key and a join token of 8 minutes at most): ask for a place, the host puts you on the
   waiting list and approves you for one hour, by hand or with the automatic tick ([ADMISSION.md](docs/ADMISSION.md)). If the host runs the public page,
   you ask there yourself: make your own keys, ask, wait, collect a bundle sealed to your key and with no private key in it
   (`poc/page/visit.py`, [PUBLIC-PAGE.md](docs/PUBLIC-PAGE.md#for-visitors-the-same-flow-from-a-browser-a-script-or-an-agent)). Later: a signed pull request for regulars
   (*coming soon*, see [DESIGN](docs/DESIGN.md#51-who-may-join-and-how)).
2. **One command:**
   ```bash
   sudo ./poc/edge-mesh join ./bundle --accept-golden-rule
   ```
3. **Check you are in:** `ping 10.77.0.2` (the control plane) works from your machine, and the host sees your node Ready (`mesh host players`).
   Step by step, with the commands to install the tools: [docs/JOIN.md](docs/JOIN.md).
   **Your own namespace:** the bundle also carries a kubeconfig for `play-<you>`, valid for your lease: `sudo ./poc/edge-mesh kubectl get pods`
   ([JOIN.md](docs/JOIN.md#use-the-cluster-your-namespace-dell) lists its messages and exit codes).
4. **Run your study lab on it:** pick one in [study.cybercirujas.club](https://study.cybercirujas.club) (for example
   `cka/1.1`) and run its `break_fix.sh break`, fix it, then `verify`.
5. **Leave:** stop the agent and Nebula; the host can kick you with `mesh host kick <you>`: your certificate and your kubeconfig stop working and your namespace is deleted.

### 3. Host your own game

You need a Linux machine with privileges, a disk with room for the control plane (a healthy SSD), and **either** a UDP port the
lighthouse can be reached on **or** (recommended) a cheap VPS for the lighthouse, which also hides your home IP.

```bash
./poc/mesh host init                        # your CA, the lighthouse, the control plane (API only on the Nebula IP)
./poc/mesh host invite alice --ttl 2h           # a bundle: cert + config + an 8 min join token. Send it privately.
./poc/mesh host players                     # who is in: node, Ready, when the certificate expires
./poc/mesh host kick alice                  # cordon, drain, delete the node, blocklist the certificate
./poc/mesh host refresh cp                  # re-apply the Nebula config of a running machine (same certificate)
./poc/mesh host down                        # end the game: remove everything
```

Letting strangers in one hour at a time, with a waiting list and limits per person (`mesh host request / approve / reap`), or automatically from a
timer (`mesh host auto on`, then `mesh host auto --once` every minute; `mesh host panic` to stop it all): [docs/ADMISSION.md](docs/ADMISSION.md). A public
page where strangers ask by themselves is optional: [docs/PUBLIC-PAGE.md](docs/PUBLIC-PAGE.md) says when you need it and how to run it.

Today `mesh host` runs the host side in Docker or in Incus VMs on your machine (`export RUNTIME=incus` for VMs); a lighthouse on a public
server is `poc/lighthouse-vps.sh` ([HOST-YOUR-OWN: a public lighthouse](docs/HOST-YOUR-OWN.md#a-public-lighthouse-on-a-separate-server), tested by
`make poc-lighthouse` and applied on the maintainer's own server). The full, tested walk-through (CAs, invite, join, placement,
revoke) is [docs/HOST-YOUR-OWN.md](docs/HOST-YOUR-OWN.md); the one-command revocation is `./poc/mesh host revoke <name>`. No machine of your own: the
same guide on AWS, step by step, is [docs/DEMO-AWS.md](docs/DEMO-AWS.md). `make poc-golden` checks a running game against every golden rule.

The **CA key** is a file in your state directory (`.state/ca/ca.key` in the PoC). **Back it up**: if you lose it you must
re-issue every player. Try the whole host flow locally first: `make poc-host`.

## When it fails

| Symptom | Cause | Fix |
| :--- | :--- | :--- |
| `edge-mesh join` exits 5: "cannot reach the lighthouse ... UDP 4242" | UDP to the lighthouse is blocked (corporate firewall, hotel) | allow outbound UDP 4242 (the host's relay is reached over the same port, so it does not help here) |
| The handshake is refused: "certificate is in the block list" | the host kicked or revoked you | ask for a new invite |
| Nebula refuses your certificate as expired or not yet valid | the invite ran out, or your clock is wrong | check the time (NTP); ask for a new invite |
| The agent log says `unauthorized` | the join token expired, or a node already registered with it and the host burned it | ask for a new invite |
| `edge-mesh join` says no `/dev/net/tun` | the machine is not privileged | use a VM, `docker run --privileged`, or WSL2 |
| Big transfers hang but small ones work | MTU: the pod network is 1250 (Nebula 1300 minus 50) | do not override the MTU |
| Pods cannot resolve names | CoreDNS is not Ready yet | wait a minute, then `kubectl -n kube-system get pods` |
| `kubectl` cannot connect | the control plane is down or you are not on Nebula | check `nebula1` is up; ask the host |

More rows (and which ones each step tests) are in the [error matrix](docs/DESIGN.md#141-error-matrix).

## Roadmap

**Built and tested:** the join, Cilium with WireGuard, placement by trust, mutual auth by policy, a namespace and a kubeconfig per player, the pool with its
waiting list and automatic tick, the public page, signed pull requests for regulars, LAN party mode, the consoles, the live page, renewal before expiry,
a machine that comes back after a restart, the match under [Agones](docs/AGONES.md) when the host chooses it, one door for the house's language models
([AI-GATEWAY.md](docs/AI-GATEWAY.md)) with a key and a budget each, and a robot that plans with one.
Each one has a suite ([FEATURES.yml](docs/FEATURES.yml)).

**Next**, with no date ([milestones](https://github.com/villadalmine/k8s-lan-party/milestones)): **v0.23**, tell the AI in words to step aside while you drive under a pod control lease (#227);
**v0.24**, agents that talk to agents, by A2A (#217); **v0.25**, the GPU as a Kubernetes resource (#218).

Later: the host's panel with actions.

Not scheduled: public servers, and the platform's open questions (the backlog milestone).

## How it differs from other projects

WireGuard overlays for Kubernetes ([Kilo](https://github.com/squat/kilo), [WireKube](https://github.com/inerplat/wirekube)),
k3s's Tailscale integration, Liqo and compute marketplaces solve neighbouring problems; this one is for learning together, in
one command, self-hosted, with a trust rule. See [REFERENCES.md](docs/REFERENCES.md).

## Contributing

[CONTRIBUTING.md](CONTRIBUTING.md): sign your commits (DCO), declare AI help (welcome if declared), one concern per PR.
Questions and ideas: Issues and Discussions. Security: [SECURITY.md](SECURITY.md). The labs come from
[study.cybercirujas.club](https://study.cybercirujas.club).
