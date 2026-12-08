# Decisions: what was decided, by whom, why, and what to check later

One log for the whole project, so we can look back and see how we are doing and what to improve. Each feature's own doc keeps its
design decisions in detail (a `## Decisions` section, e.g. [LIVE-PAGE.md](LIVE-PAGE.md), [CONSOLE-MODES.md](CONSOLE-MODES.md)); this
file records the decisions that shaped the project's direction, its process and its releases, and links to the detail.

**How to add one.** A new row at the top of its section, in the same PR as the change it decides (or right after the decision, if it
is the owner's and changes nothing yet). Every row says: when, who decided (the maintainer, or the author of a PR with its review), what,
why, where it is recorded in detail (an issue, a PR or a doc of this repository), and **what to check later** to know whether it was
right. A decision that turns out wrong is not deleted: a new row supersedes it and says what was learned (`superseded by D-...`).

**How to review.** At each release: read the "check later" column of the rows of the last releases, write what was found in the
release's PR or its What's new, and add a row when it changes a decision.

IDs are `D-<date>-<n>`. "Owner" is the maintainer; "PR #n" is the pull request that decided it, with its independent review.

## Process and releases

| ID | Who | Decision | Why | Detail | Check later |
| :- | :- | :- | :- | :- | :- |
| D-2026-12-08-2 | Owner | **`--admin` for every v0.11 PR** (#165, the parts of #161: #162, #163, #164, and the v0.11 release PR), each only once its CI, its lab (when it touches the cluster) and its independent review are green. | main's ruleset BLOCKS clean single-identity PRs (#155, #156, #165) without saying why; asking per PR stalled every merge. | this row; D-2026-11-26-1 | Find why GitHub blocks them; then no exception is needed. |
| D-2026-12-07-1 | Owner | **One theme per release.** The next releases take what is left one small milestone at a time (v0.11 host operations, v0.12 brains config and map, v0.13 perception and tactics, v0.14 friends and foes, v0.15 detector, v0.16 GPU nodes, v0.17 learning spikes, v0.18 LLMs, v0.19 panel actions), not everything in one. | v0.10 took five issues at once; a smaller release is reviewed, tested and shown faster, and a problem shows sooner. | milestones v0.11-v0.19 (reordered 2026-12-08), #161 | Time from milestone start to release; findings per PR. |
| D-2026-12-07-2 | Owner | **Rebuild the week demo** (down + up) when its mesh certificates expired on 2026-12-05, with 14 days instead of 7. | /live had to show v0.10 running; nothing could renew the certificates in place. | #161 (the outage), #163 and #164 (renewal in place) | Renewal in place should make the next rebuild unnecessary. |
| D-2026-12-07-3 | Owner | **Stop after v0.10** to try it hands-on (play, build an own cluster) before more features. | The owner wants to know the system by using it, not only by reading PRs. | the v0.10.0-poc release | What the owner found hard when trying it: those are the next docs and fixes. |
| D-2026-12-02-1 | Owner | **The whole v0.10 milestone** (#121, #122, #143, #148) plus the live page fully automatic for self-hosters, then publish and stop. The owner's first plan was the admission tick on a timer; #152 (PR #154) chose `live auto` syncing instead (D-2026-12-02-7). | Close a clear milestone before stepping back. | milestone v0.10.0, #152 | Superseded for the future by D-2026-12-07-1 (smaller milestones). |
| D-2026-12-02-3 | Claude, after #154 was BLOCKED | **Cherry-pick and rebase always with the project identity** (`-c user.name=... -c user.email=...`). | A cherry-pick with the machine's git user made #154 BLOCKED. | PR #154 | No PR BLOCKED by a foreign committer again. |
| D-2026-12-02-4 | Process | **Every PR gets an independent review and a lab run** on the lab's NAS-backed pool; findings go in the PR's ledger, lows in #20. | v0.10's reviews found highs in #154 (DM38's ghost view) and #156 (the drive pulls broke the stream) and 14 mediums (#154: 4, #155: 5, #156: 3, #159: 2); verify-ci and unit tests found others (#156's ledger). | PR ledgers #154, #155, #156, #159 | Findings per PR and their severity, per release. |
| D-2026-12-01-1 | Owner | **Lab VMs on the NAS-backed pool** first; never the local default pool without asking. | The local pool reached 87 %. | this row | Lab run times on the NAS (poc-doom about 55 min). |
| D-2026-11-27-1 | Owner | **No fake UI**: pages show real host data only, never mockups or sample data. | A demo must be the system, not a picture of it. | this row; every What's new is a recorded run (`make showcase-doom`) | Every What's new built from a real run (v0.10: yes). |
| D-2026-11-26-1 | Owner | **`gh pr merge --admin` only with explicit authorization per PR** when main's ruleset shows BLOCKED for "unattributed changes"; never a replacement PR to dodge it (#118 was refused as undermining oversight). Later authorizations: #114, #115, #117 (v0.6/v0.7), #123, #124 (v0.8), #126, #127 (v0.9), #154, #155, #156, #157, #160 (v0.10), D-2026-12-08-2 (v0.11). | The rule protects oversight; GitHub does not say why it blocks. | PRs #114, #118 | See D-2026-12-08-2. |

## Product and design

| ID | Who | Decision | Why | Detail | Check later |
| :- | :- | :- | :- | :- | :- |
| D-2026-12-08-1 | Claude, #161 | **Renew a node by re-signing its same public key** with the CA that issued it, delivered through the node's own namespace (or pushed to a machine the host reaches); a pool place is not renewed (its end is the lease's: extending a lease is its own decision). The node checks Nebula took it and puts the old one back if not. | No secret has to move (a certificate is public); the channel already exists; leases stay the host's decision. | #161, #163 (design comment) | Whether the node's kubeconfig lasts long enough to fetch the renewal; how far ahead to warn (#162: a day). |
| D-2026-12-07-4 | Claude, measured | **No protocol change for post-quantum now.** Web TLS (X25519MLKEM768) and SSH (mlkem768x25519) are already hybrid post-quantum; WireGuard and Nebula are classical only. Cheap step: a WireGuard preshared key; Nebula to review later. | The 2026-12 statements by Anthropic, OpenAI and the NSA ask to migrate to NIST's post-quantum standards and say there is no immediate threat; ML-KEM and ML-DSA are not broken in practice. | measured with `openssl s_client` and `ssh -v` on 2026-12-07; sources: CNBC and CyberScoop, 2026-12-03 | Nebula's post-quantum support; data that must stay secret for years crossing the mesh. |
| D-2026-12-02-5 | PR #156 | **Driving a robot is the public page's only write path, and narrow**: a held set of 8 key names, a one-use puzzle per session, a cookie bound to the address, one robot per address and per driver, the host pulls (the page never connects in). Off with `drive_claims_per_origin_hour: 0`. | The first public input into a host's lab; every wider option (text, a player's game) is a bigger attack surface. | LIVE-PAGE.md "Drive a robot (#122)", LV14-LV19 | Abuse seen on the VPS (429s, rests); whether 10 minutes and 3 sessions an hour are right. |
| D-2026-12-02-7 | PR #154 | **`live auto` syncs parties and views, never runs the admission tick**: nobody is expelled and no machine removed by it. So it does not warn about expiries either (#162: the tick does). | The tick expels and deletes VMs; an unattended page must not. | LIVE-PAGE.md, "What runs on its own, and what does not (#152)" under "On its own, and its switch (#119)" | Whether self-hosters need the tick on a timer anyway (#161 may change that). |
| D-2026-12-02-8 | PR #151 | **A player plays in the house only under their nickname**; another name or a second client closes their party and is kicked. | What the broadcast shows under a nickname must be that player. | LIVE-PAGE.md, "Who plays under which name (#148)" under "L8: join and play" | Kicks seen in the week demo's server log. |
| D-2026-12-01-2 | Owner | **The robot brains ladder**: from random and pattern to reflex, map, tactics, detection, learning and LLMs, each a profile chosen by file, API and panel. The actions panel: the host chooses remote login (default) or public show-verbs (opt-in, #116). | One runtime, the decision swapped per level; every level measured. A public action is the host's choice, never a default. | #128, #116 | CPU per profile (CAPACITY.md) and what each level adds. |
| D-2026-11-27-2 | Owner | **The public dashboard shows counts only**: no name, address or key. | A public page must not identify a player or a machine. | PANEL.md, PUBLIC-PAGE.md | Nothing but counts in `/api/v1/panel` (checked by tests). |
| D-2026-11-04-1 | PR #78 | **Frags are data, never a test condition**; re-applied by PR #155 for the brains (DM40 measures CPU and behaviour). | Robots may or may not meet in a few minutes; a strict "reflex beats pattern" made the lab flaky. | DESIGN.md (the Doom match), LIVE-PAGE.md "The robots' brains (#121)" | Frags across runs once the aim rule sees real enemies (#129-#134). |

## Superseded

- D-2026-12-02-1's "the admission tick on a timer" by D-2026-12-02-7 (`live auto` syncs instead).
