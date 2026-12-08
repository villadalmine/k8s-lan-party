# Decisions: what was decided, by whom, why, and what to check later

One log for the whole project, so we can look back and see how we are doing and what to improve. Each feature's own doc keeps its
design decisions in detail (a `## Decisions` section, e.g. [LIVE-PAGE.md](LIVE-PAGE.md), [CONSOLE-MODES.md](CONSOLE-MODES.md)); this
file records the decisions that shaped the project's direction, its process and its releases, and links to the detail.

**How to add one.** A new row at the top of its section, in the same PR as the change it decides (or right after the decision, if it
is the owner's and changes nothing yet). Every row says: when, who decided (the maintainer, or the author of a PR with its review), what,
why, where it is recorded in detail, and **what to check later** to know whether it was right. A decision that turns out wrong is not
deleted: a new row supersedes it and says what was learned (`superseded by D-...`).

**How to review.** At each release: read the "check later" column of the rows of the last releases, write what was found in the
release's PR or its What's new, and add a row when it changes a decision.

IDs are `D-<date>-<n>`. "Owner" is the maintainer; "PR #n" is the pull request that decided it, with its independent review.

## Process and releases

| ID | Who | Decision | Why | Detail | Check later |
| :- | :- | :- | :- | :- | :- |
| D-2026-12-07-1 | Owner | **One theme per release.** The next releases take what is left one small milestone at a time (v0.11 host operations, v0.12 brains config and map, v0.13 perception and tactics, v0.14 friends and foes, v0.15 detector, v0.16 GPU nodes, v0.17 learning spikes, v0.18 LLMs, v0.19 panel actions), not everything in one. | v0.10 took five issues at once; a smaller release is reviewed, tested and shown faster, and a problem shows sooner. | milestones v0.11-v0.19 (reordered 2026-12-08) | Time from milestone start to release per milestone; how many findings per PR. |
| D-2026-12-07-2 | Owner | **Rebuild the week demo** (down + up) when its certificates expired, with 14 days instead of 7. | /live had to show v0.10 running; nothing could renew the expired certificates in place. | HANDOFF (local), #161 | Renewal in place (#163, #164) should make the next rebuild unnecessary. |
| D-2026-12-07-3 | Owner | **Stop after v0.10** to reflect and try it hands-on (play, build an own cluster) before more features. | The owner wants to know the system by using it, not only by reading PRs. | memory `v010-plan` | What the owner found hard when trying it: those are the next docs/fixes. |
| D-2026-12-02-1 | Owner | **The whole v0.10 milestone** (#121, #122, #143, #148) plus the live page fully automatic (#152) for self-hosters, then publish and stop. | Close a clear milestone before stepping back. | milestone v0.10.0 | Superseded for the future by D-2026-12-07-1 (smaller milestones). |
| D-2026-12-02-2 | Owner | **`gh pr merge --admin` only with explicit authorization per PR** when main's ruleset shows BLOCKED for "unattributed changes" (#154, #155, then #156, #157 and the v0.10 release PR). Never a replacement PR to dodge it. | The rule protects oversight; GitHub does not say why it blocks. | memory `main-ruleset-extra-approval` | Find out why clean, single-identity commits are BLOCKED (#155); then this needs no exception. |
| D-2026-12-02-3 | Claude, per review | **Cherry-pick and rebase always with the project identity** (`-c user.name=villadamine -c user.email=...`). | A cherry-pick with the machine's git user made #154 BLOCKED. | memory `main-ruleset-extra-approval` | No PR BLOCKED by a foreign committer again. |
| D-2026-12-02-4 | Process | **Every PR gets an independent review and a lab run on the NAS pool**; findings go in the PR's ledger, lows in #20. | The reviews of v0.10 found a high (#156: the drive pulls broke the stream) and nine mediums that unit tests did not. | PR ledgers #155, #156 | Findings per PR and their severity, per release. |
| D-2026-12-01-1 | Owner | **Lab VMs on the NAS pool** (nas-tanque) first; never the local default pool without asking. | The local pool reached 87 %. | memory `lab-pool-nas-first` | Lab run times on the NAS (poc-doom ~55 min). |
| D-2026-11-27-1 | Owner | **No fake UI**: pages show real host data only, never mockups or sample data. | A demo must be the system, not a picture of it. | memory `no-fake-ui` | Every What's new built from a real recorded run (v0.10: yes). |

## Product and design

| ID | Who | Decision | Why | Detail | Check later |
| :- | :- | :- | :- | :- | :- |
| D-2026-12-08-1 | Claude, #161 | **Renew a node by re-signing its same public key**, delivered through the node's own namespace; a player's renewal extends its lease and is an explicit host verb. | No secret has to move (a certificate is public); the channel already exists; leases stay the host's decision. | #161-#164 | Whether the node's kubeconfig lasts long enough to fetch the renewal; how far ahead to warn. |
| D-2026-12-07-4 | Claude, measured | **No protocol change for post-quantum now.** Web TLS (X25519MLKEM768) and SSH (mlkem768x25519) are already hybrid post-quantum; WireGuard and Nebula are classical only. Cheap step: a WireGuard preshared key; Nebula to review later. | The 2026-12 alerts (Anthropic, OpenAI, NSA) ask to migrate to NIST PQC, and say there is no immediate threat; ML-KEM and ML-DSA are not broken in practice. | this row | Nebula's post-quantum support; data that must stay secret for years crossing the mesh. |
| D-2026-12-02-5 | PR #156 | **Driving a robot is the public page's only write path, and narrow**: a held set of 8 key names, a one-use puzzle per session, a cookie bound to the address, one robot per address and per driver, the host pulls (the page never connects in). Off with `drive_claims_per_origin_hour: 0`. | The first public input into a host's lab; every wider option (text, a player's game) is a bigger attack surface. | LIVE-PAGE.md "Drive a robot", LV14-LV19 | Abuse seen on the VPS (429s, rests); whether 10 minutes and 3 sessions an hour are right. |
| D-2026-12-02-6 | PR #155 | **Frags are data, never a test condition**; the brains are measured by CPU and behaviour. | Robots may or may not meet in 5 minutes; a strict "reflex beats pattern" made the lab flaky. | DESIGN.md, CAPACITY.md | Frags across runs once the aim rule sees real enemies (#129-#134). |
| D-2026-12-02-7 | PR #154 | **live auto syncs parties and views, never runs the admission tick**: nobody is expelled and no machine removed by it. | The tick expels and deletes VMs; an unattended page must not. | LIVE-PAGE.md "What runs on its own" | Whether self-hosters need the tick on a timer anyway (#161 may change that). |
| D-2026-12-02-8 | PR #151 | **A player plays in the house only under their nickname**; another name or a second client closes their party and is kicked. | What the broadcast shows under a nickname must be that player. | LIVE-PAGE.md "Who plays under which name" | Kicks seen in the week demo's server log. |
| D-2026-12-01-2 | Owner | **The robot brains ladder**: from random and pattern to reflex, map, tactics, detection, learning and LLMs, each a profile chosen by file, API and panel. | One runtime, the decision swapped per level; every level measured. | #128, memory `robot-brains-plan` | CPU per profile (CAPACITY.md) and what each level adds. |
| D-2026-11-27-2 | Owner | **The public dashboard shows counts only**; actions: the host chooses remote login (default) or public show-verbs (opt-in). | No name, address or key on a public page. | PUBLIC-PAGE.md, #116 | Nothing but counts in `/api/v1/panel` (checked by tests). |

## Superseded

None yet.
