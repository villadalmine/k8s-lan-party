# PoC status (2026-11-16)

Where the proof of concept stands, what was proven, and what is still open.
the maintainer's rule for this phase: make it work first, write down every place where security was relaxed, then harden it. Phases A, B and C
are done; this page records what each one proved and what is still relaxed.

```mermaid
flowchart LR
  N["node (VM / Docker / kind)"] -->|"Nebula cert (two CAs) + bundle"| LH["lighthouse"]
  N -->|"Nebula overlay (UDP 4242), narrowed firewall"| CP["k3s control plane (own)"]
  CP --> C["Cilium 1.20.3, tunnel mode"]
  C --> WG["WireGuard node-to-node (UDP 51871)"]
  C --> MA["mutual auth: SPIRE 1.15.3 (beta), non-root, PVC"]
  CP --> KY["Kyverno 1.19.1: trust-based placement"]
```

## Host read views (#103, PR #110; 2026-11-15)

Implementation `920dc93`, with the RFC baseline wording corrected in `0f8d22b`:

- `make test`: 131 repository tests passed (3 skipped), 384 PoC tests passed. The focused independent reviewer run passed 94 tests.
- Real Chromium through an SSH tunnel to the lab host: Pool capacity/queue/leases, Public page, Metrics, Players and disabled host-only
  verbs render without JavaScript errors; the web token leaves the address bar. Separate actual page/mesh/puller/console verification
  proves unknown before a report, open after the puller reports, and closed with the page operator switch while admission stays open.
  The view displays the observation time and age and explicitly says it is not live. No mocked API responses or new mesh credentials.
- Independent reviews: [initial](https://github.com/villadalmine/k8s-lan-party/pull/110#pullrequestreview-5912450349) found one medium RFC
  consistency issue; [re-review](https://github.com/villadalmine/k8s-lan-party/pull/110#pullrequestreview-5912460912) verified it fixed on
  `0f8d22b`, with no open findings.
- Browser follow-up: the optional `poc/console/check-browser.cjs` (added in `4679711`) fails against `0f8d22b` when a rapid tab switch
  leaves the header on loading, and passes after the UI-only fix `cdfbe4f` for unknown, open and operator-closed page states. It delays
  a real response without replacing its body; runtime dependencies and authority are unchanged.
- Lab regression on `0f8d22b`: **poc-console RESULT PASS, 19/19** (K01, K02, K10-K26), including the real lease expiry with the daemon stopped. **poc-page RESULT PASS, 31/31** (G01-G27, G09c, G25b), including the puller observation and public page lifecycle. The initial attempt was stopped after console startup failed because an existing demo already held its loopback port (`Address already in use`). The retry used a free port on both ends and preserved the existing demo. This was a port allocation error, not a test failure. Both suite results are recorded in the generated subset table below.

## Proven, with identical output across two runs

| Step (script) | Dell Incus VMs | WSL2 k3s-in-Docker | WSL2 kind |
| :--- | :--- | :--- | :--- |
| Join, 17 checks (`poc-join`), now with the narrowed firewall (J13) and the pool CA for `public` nodes. Since issue #59 the suite pins its game (`CNI=flannel TAINT=no`, like `poc-placement` and `poc-vm` pin theirs): a `TAINT=yes` left in the shell (TRY-IT.md recipe 2) tainted n1 and n2, the study lab's pod (it tolerates nothing) found no node and J11/J12 failed | PASS x2 | earlier version PASS; on an Ubuntu 24.04 VM with Docker 29.1.3 (Dell): PASS x2 identical with `TAINT=yes CNI=cilium` exported and once more with a clean shell, same output (2026-11-03, code head 3537d16 of #64); main 9ea8ab2 alone fails J11/J12 with `TAINT=yes` | n/a |
| `poc-host` / `poc-weakness` (11 and 8 checks in these runs; 14 and 8 today, see *Regression*) | PASS x2 | earlier version PASS | n/a |
| Cilium + WireGuard over Nebula, pod to pod, DNS, MTU, 30 MB md5, firewall check | PASS x2 (23 steps); 24 PASS on 2026-10-26 (1 run) | PASS (1 run, see report) | PASS (SPIRE steps too) |
| **#8 closed** (`poc-vm`, 34 checks at the time (V103 new; 36 today, see *Regression*), remote nodes tainted as in a real join): `cilium-dbg encrypt status` with every other node a peer and its own published key (V06), the kernel's WireGuard peers are exactly the other nodes' keys (V06b), a remote node's Cilium token cannot rewrite another node's key (V06c, the CiliumNode guard), the CNI drop-in on every node (V06d), the MTU set once (V11), mutual auth: the twin on a node with an identity passes, the twin on a node without one is dropped with "Authentication required", and is let in once its node has an identity again (V98-V102) | PASS (2026-10-28, head 8d772c4: x2 identical, 33 checks). On the head of round 2 (34 checks): run 1 PASS; run 2 failed V101/V102 because the API server could not reach n1's kubelet (`502` on exec) while the Dell was loaded: a transient of the environment, not rerun, not counted as x2 | `poc-cilium` PASS x2 identical (23 steps) on 8d772c4; `poc-kind` 1 run PASS (20 steps) on 8d772c4 (the repeat was stopped for low memory) | `poc-kind`: see Docker column |
| **#13** gateway and BGP on own nodes only (`poc-bgp`, 20 checks, 6 of them negative; G09b: no identity but the host can change a node's trust labels, k3s controller credential included): BGP config selects `trust=own`, the pool selects Services; the own node Established, the remote nodes without a BGP instance; a remote node cannot select itself (kubelet credential), its Cilium token writes no BGP object, Node or Service, root on it gets no session from the router; Envoy Gateway and cert-manager on own nodes; the certificate issued from the Gateway; HTTPS from the router verifies against the local CA; an unlabelled LoadBalancer gets no address; no route through a remote node | PASS x2, identical output (2026-10-28), also on the round-2 head with the node trust freeze | n/a | n/a |
| Encryption on the wire (canary in clear only on `cilium_wg0`, none on `nebula1`) | PASS x2 | PASS | PASS |
| Mutual auth (SPIRE), non-root, PVC, survives a restart (V92-V97) | PASS 10 of 10 runs after the MSS fix of 2026-10-21 (the earlier flake, 1 of 4 runs failing V92, had a root cause: see below); PASS again on 2026-10-26 with the supervised agent | PASS (1 run, see report) | PASS (3 runs) |
| **B3** two CAs (`poc-ca`, 13 checks) | PASS x2 | not run | n/a |
| **Lighthouse on a separate public server** (`poc-lighthouse`, 23 checks): prepare / sign / deploy are idempotent, its key is made on the server, its metrics answer, a player joins through it, `revoke` reaches it; `mesh host refresh` leaves an unchanged machine alone (P12c), brings the API and the node back after a change that restarts Nebula (P12d) and reloads without a restart otherwise (P12e) | PASS (2026-10-27, one run with 21 checks and one with the 23 on the merged tree) | not run | n/a |
| **C** trust-based placement with Kyverno (`poc-placement`, 30 checks in these runs, 31 today with L52b, 14 of them negative, 2 more stay Pending by design) | PASS x2 | PASS (1 run) | n/a |
| **Admission with manual approval** (`poc-admission`, 31 checks, [ADMISSION.md](ADMISSION.md)): request, approve, join, `reap` burns the join token and a second machine presenting it is refused, a non-cooperative copy of a bundle is refused by the node guard and cut with the lease, another guest's issued name is refused by its node password, a name whose node password k3s dropped leaves the guard, places full, the lease ends, `reap` expels, the next one in line enters, `reap --all` | PASS (2026-10-27: the 31-check version once, in its own Incus project; earlier versions of the suite 7 times) | not run | n/a |
| **Automatic pool, phase B1** (`poc-admission-auto`, 37 checks, [ADMISSION.md](ADMISSION.md)): `auto on`, one tick approves two and the third waits, the outbox bundle (0600, the same files), both join, a copy of a bundle refused by the node guard, the tick burns the tokens, `expiring` once, one tick expels at the end (no stray Node left) and only then promotes, the copy's tunnel cut, a burned token refused, auto off only warns and expels, the daily cap refuses a third request of one identity, `panic` (idempotent, exit 7 while on, `--clear`), the notify hook got every event in order, the metrics | PASS (2026-10-27: the 37-check version three times in its own Incus project, the last two (node passwords, 8-minute tokens) with identical output; the 36-check version once, project default, before the node guard); PASS again on 2026-10-28 with every invite making a namespace and a kubeconfig and the idle kick switched off for it (one run, own Incus project; `poc-host` 11 and `poc-revoke` 10 PASS the same day, one run each) | not run | n/a |
| **The pool's cluster side and the player's own access, issues #9 and #11** (`poc-pool`, 30 checks, [ADMISSION.md](ADMISSION.md), [JOIN.md](JOIN.md)): one tick approves two and the third waits; `play-<name>` per player (Pod Security restricted, quota, limits, RBAC, NetworkPolicy, the participant guard); an unlabelled (private) pod pinned to its player's own node, bound to it by name (a stranger labelling his node with the player's name changes nothing), a shareable one allowed on another's; one player's pods cannot reach another's; a kubeconfig whose token is the namespace's ServiceAccount and expires with the bundle's certificate at the end of the lease, with no node credential in it; the kubelet's credential cannot act in the namespace; the error matrix rows 6, 7, 8, 9 and 11 for real through `edge-mesh kubectl` (exit 10 to 14, fixed messages); no secret anywhere, no node, no other namespace, no quota lifted, no RoleBinding, no token, no relabel; a privileged pod, a NodePort, externalIPs and a pod pinned to the control plane refused; a second request from the same address deferred and not admitted with a place free (approve exit 6) and through the cooldown; the rate limit; `X-Forwarded-For` only from the trusted proxy; the idle kick (a node that runs nothing) frees the place for the next one; a lease ended by hand kills its token at once (401 long before its expiry); at the lease end one tick removes node, namespace and token, the certificate is blocklisted and expired; the place is reused; since issue #59 the suite pins `TAINT=no` (the participant's pods tolerate nothing; trust taints are not supported with the pool, DESIGN.md 14) | PASS (2026-10-28 and 2026-10-29, its own Incus project): the final code (30 checks, head `1e86bc4`) passed in full twice, once on each day (a run in between lost two VMs to load on the lab host after PL21b, and PL22-PL24 failed for that reason, not the code); two earlier identical runs of the 29-check version at `d952cca` (PL22-PL24 unchanged since); a first run found two bugs of the suite itself, fixed before them. The two full passes were not diffed against each other. 2026-11-03 (code head 3537d16 of #64, own Incus project, `TAINT=yes CNI=cilium` exported): PASS, 30 checks, one run | not run | n/a |
| **Join by signed PR** (`poc-participants`, 33 checks, offline; `poc-participants-e2e`, 11 checks, Incus VMs; issue #12, [participants/README.md](../participants/README.md)): the real cosign against a **local TEST CA** playing Fulcio; a valid signed PR passes; another identity, another account id, another workflow or OIDC issuer, an untrusted CA, a key instead of keyless, an unsigned or tampered file, a replay by another author, trust `own` (never through a PR), a taken or reserved node name, a join PR that touches code: each fails; the issuing side re-verifies main, issues the participant's own public key, delivers the bundle age-encrypted and cosign-signed and refuses a forged one; on the VMs she joins with her own key and, once her file leaves main, one sync cuts her from the lighthouse and the API | PASS x2 (both suites, 2026-10-28) | `poc-participants` PASS (WSL, 2 runs) | n/a |

| **Relay and NAT** (`poc-nat`, 26 checks, issue #15): two routers (nftables), the control plane behind one and a player behind the other; port-preserving NAT gives a direct tunnel and the lighthouse carries none of the data (N09-N10); symmetric NAT on both sides and no relay: no path at all (N15, the negative); `lighthouse-vps.sh sign --relay`: the player reaches the control plane through the lighthouse, which carries the bytes (about 2.35 times the payload, N20) and does not bypass the far end's firewall (N21); a real player joins through it, Ready, the API reaches its kubelet (N22-N24); revoke cuts it, relay included: the lighthouse holds her fingerprint and she cannot reach it (N25), and a failed sync to the lighthouse makes `revoke` exit 5 (N26). Numbers in DESIGN.md 15.1 | PASS x2 (2026-10-28, the final script, identical output; earlier versions of the suite passed six times while it was written) | not possible (the suite builds its NATs with Incus) | n/a |
| **A participant on a cloud VM in another network** (issue #14 row "Cloud VM"): the admission cycle of the demo against the public lighthouse: request, approve, `edge-mesh join` from an AWS eu-west-1 VM (t3.small, amd64, Ubuntu 24.04), node Ready about 1 min later with trust `public`, join token burned by the reap, `reap`, blocklist, the expelled one no longer reaches the control plane, metrics; the VM destroyed and nothing left billing | n/a (run from the maintainer's own tooling, the same `edge-mesh` and `mesh`) | PASS (`TODO OK`, 2026-10-28, one run) | n/a |
| **A cloud arm64 VM and a WSL2 distro as players, a control plane behind two NATs, the lighthouse + relay on a cloud VM** (issue #25 mixed run, by hand): the arm64 VM (t4g.small) joined as `friends`, the WSL2 distro as `public`, both Ready through the relay (`(relayed)` in their Nebula logs), `shared-app` pods landed on each by trust, a private pod naming one was refused, `revoke` cut both; everything destroyed, nothing billing | n/a | PASS (2026-10-28, one run) | n/a |
| **Join refusals** (`tests/test_join_refusal.py`, issue #14): the golden rule not accepted (exit 3), not root (exit 6), root in a plain Docker container without `/dev/net/tun` (exit 4, nothing started), and the positive control (the same container with the device passes that check) | n/a | PASS (WSL2 Docker, 2026-10-28) | CI runs it on every pull request (it fails instead of skipping when CI has no Docker) |
| **Native WSL2 as a node** (issue #14, by hand, [JOIN.md](JOIN.md) "In WSL2"): a fresh Ubuntu 24.04 distro joined through the relay, Ready in seconds, a pod ran on it, `kubectl exec` reached it, revoke cut it. In a distro with Docker Desktop's integration the kubelet cannot start (its mount table, TROUBLESHOOTING.md): the join now exits 7 and says so (before, it printed `joined`). The join that waits for the Node passed `poc-join` (17) on Incus VMs on 2026-10-28 (one run) | n/a | the distro itself, not Docker: PASS twice (2026-10-28: once against the `poc-nat` lab, once in the mixed run of issue #25); the refusal (exit 7) once | n/a |
"x2" = two runs whose `diff` is empty. Last full run of the step-2 loop (`vm/run-all.sh`, six suites, no table): 2026-10-26, Dell Incus VMs,
after the agent supervision, one run each, all PASS (join 17, host 11, weakness 8, CAs 13, revoke 10, placement 30; `vm/poc-vm.sh` 24;
`vm/poc-placement.sh` 30, with the step counts of that day). The table under *Regression* is the latest full `make regression`: 2026-11-12,
agnhost pinned by digest (#84), 21 suites all PASS plus `poc-down` on both runtimes (29 runs). It replaced the v0.2.0 table (2026-11-04, commit
`7e191e6`, 20 suites all PASS, 27 runs counted the same way), which stays in the history of this file.

## Regression (`make regression`, issue #62)

`make regression` runs every suite of [FEATURES.yml](FEATURES.yml) in the catalog's order, one at a time, each with its own state directory
(the Incus ones in a project of their own, on an underlay checked free on the host), and does not stop at the first failure. It writes the table
below: per suite the runtime and the RESULT line, per feature the result of exactly the steps the catalog names. `SKIP(docker)` = the host has
no Docker (never a failure); `PARTIAL` = some of the feature's suites passed and the others were skipped or not run; `NOT RUN` = left out with
`ONLY=`; `NOT RUN(docker)` = the suite ran on Incus, so its Docker code paths were not proved (`REGRESSION_RUNTIME=docker-vm` runs
them in a VM of the run on a host without Docker; a suite then has one row per runtime). The same commit on the same host and
UTC day gives the same table.

The table below is the full `make regression` of 2026-11-14 on `dd64157` (the web console, #89; its tree is that of `1055f56`, the same commits rebased on main after #97 was squashed), put together from three passes on the same commit. The first pass ran all 30 runs: 21 PASS; `poc-kind` ran out of its time (no RESULT line, every step FAIL); `poc-console` failed 8 steps because its first, `mesh host init`, could not start the shared bridge's DNS (`dnsmasq: failed to create listening socket for 10.83.0.1: Address already in use`) and every later step needed that game; and 8 runs (`poc-participants-e2e`, `poc-page`, `poc-nat`, `poc-bgp`, `poc-vm`, `poc-golden` and both `poc-down`) were `SKIP(pool)`, the Incus pool past 85% with the Docker VM up. The second pass ran `poc-kind` and `poc-console` alone: both PASS (20 and 18 checks), so neither failure repeated; `poc-party`, right before `poc-console` in the first pass, had run the same `mesh host init` and passed, and no cause was found beyond the bridge's DNS being busy at that moment. The third pass ran the skipped Incus suites in a project of their own, without the Docker VM: all PASS, and the Incus `poc-down` tore it down; the Docker `poc-down` stays `SKIP(pool)` (the Docker VM is removed by the run itself). The rows below show the later passes' results for those suites. The earlier tables stay in the history of this file.

<!-- regression:begin generated by make regression (poc/regression.sh, scripts/features.py); change docs/FEATURES.yml or the suites, not this table -->
Commit `dd641579a23d`, 2026-11-14, runtime for docker|incus suites: docker-vm (docker and kind suites in an Incus VM, docker|incus suites on both); docker no, incus yes, kind no; left behind: nothing.

| Suite | Runtime | Result | Steps |
| :--- | :--- | :--- | :--- |
| `poc-participants` | none | PASS | 33 PASS |
| `poc-cilium` | docker | PASS | 23 PASS |
| `poc-kind` | kind | PASS | 20 PASS |
| `poc-join` | docker | PASS | 17 PASS |
| `poc-join` | incus | PASS | 17 PASS |
| `poc-host` | docker | PASS | 14 PASS |
| `poc-host` | incus | PASS | 14 PASS |
| `poc-weakness` | docker | PASS | 8 PASS |
| `poc-weakness` | incus | PASS | 8 PASS |
| `poc-ca` | docker | PASS | 13 PASS |
| `poc-ca` | incus | PASS | 13 PASS |
| `poc-revoke` | docker | PASS | 10 PASS |
| `poc-revoke` | incus | PASS | 10 PASS |
| `poc-placement` | docker | PASS | 31 PASS |
| `poc-placement` | incus | PASS | 31 PASS |
| `poc-lighthouse` | incus | PASS | 23 PASS |
| `poc-admission` | incus | PASS | 31 PASS |
| `poc-admission-auto` | incus | PASS | 37 PASS |
| `poc-pool` | incus | PASS | 30 PASS |
| `poc-party` | incus | PASS | 17 PASS |
| `poc-console` | incus | PASS | 18 PASS |
| `poc-doom` | incus | PASS | 20 PASS |
| `poc-participants-e2e` | incus | PASS | 11 PASS |
| `poc-page` | incus | PASS | 29 PASS |
| `poc-nat` | incus | PASS | 26 PASS |
| `poc-bgp` | incus | PASS | 20 PASS |
| `poc-vm` | incus | PASS | 36 PASS |
| `poc-golden` | incus | PASS | 31 PASS, 1 DEP |
| `poc-down` | docker | SKIP(pool) | - |
| `poc-down` | incus | done (teardown) | - |

| Feature | Result | Proven by |
| :--- | :--- | :--- |
| `join` | PASS | `poc-join` (docker) J01-J07, J15-J16: PASS; `poc-join` (incus) J01-J07, J15-J16: PASS; `poc-vm` V01, V04: PASS |
| `study-lab` | PASS | `poc-join` (docker) J09-J12: PASS; `poc-join` (incus) J09-J12: PASS |
| `host-your-own` | PASS | `poc-host` (docker) H01-H09c: PASS; `poc-host` (incus) H01-H09c: PASS |
| `api-members-only` | PASS | `poc-host` (docker) H02, H02b: PASS; `poc-host` (incus) H02, H02b: PASS; `poc-golden` G6.1-G6.2: PASS |
| `nebula-firewall` | PASS | `poc-join` (docker) J13: PASS; `poc-join` (incus) J13: PASS; `poc-cilium` C13-C14: PASS; `poc-vm` V14-V15: PASS |
| `mtu-once` | PASS | `poc-join` (docker) J08: PASS; `poc-join` (incus) J08: PASS; `poc-cilium` C10-C11: PASS; `poc-kind` K10-K11: PASS; `poc-vm` V11-V12: PASS |
| `join-token-burn` | PASS | `poc-join` (docker) J14: PASS; `poc-join` (incus) J14: PASS; `poc-admission` A09, A11-A13: PASS; `poc-admission-auto` AA15, AA23-AA24: PASS; `poc-golden` G4.1-G4.3: PASS |
| `node-guard` | PASS | `poc-admission` A15-A18, A30: PASS; `poc-admission-auto` AA13, AA20: PASS |
| `admission-manual` | PASS | `poc-admission` A01-A08, A10, A14, A19-A29, A31: PASS |
| `admission-auto` | PASS | `poc-admission-auto` AA01-AA12, AA14, AA16-AA19, AA21-AA22, AA25-AA37: PASS |
| `host-console` | PASS | `poc-console` K01, K02, K10-K25: PASS |
| `pool` | PASS | `poc-pool` PL01-PL25: PASS |
| `party` | PASS | `poc-party` PY01-PY17: PASS |
| `doom` | PASS | `poc-doom` DM01-DM20: PASS |
| `public-page` | PASS | `poc-page` G01-G26: PASS |
| `lighthouse-external` | PASS | `poc-lighthouse` P01-P15: PASS; `poc-page` G02: PASS; `poc-nat` N02-N03: PASS |
| `revoke` | PASS | `poc-revoke` (docker) R01-R10: PASS; `poc-revoke` (incus) R01-R10: PASS; `poc-join` (docker) J17: PASS; `poc-join` (incus) J17: PASS; `poc-lighthouse` P16-P17: PASS; `poc-nat` N25-N26: PASS; `poc-golden` G5.1-G5.5: PASS |
| `two-level-ca` | PASS | `poc-ca` (docker) B01-B13: PASS; `poc-ca` (incus) B01-B13: PASS; `poc-golden` G8.2, G9.1: PASS |
| `placement` | PASS | `poc-placement` (docker) L01-L45: PASS; `poc-placement` (incus) L01-L45: PASS; `poc-golden` G2.1-G2.7: PASS |
| `trust-freeze` | PASS | `poc-placement` (docker) L50-L53: PASS; `poc-placement` (incus) L50-L53: PASS; `poc-bgp` G09-G09b: PASS; `poc-golden` G7.2: PASS |
| `golden-rules` | PASS | `poc-golden` G1.1-G2.7, G3.1-G10.1: PASS |
| `encrypted-pod-network` | PASS | `poc-cilium` C01-C09, C12, C13b: PASS; `poc-vm` V03-V06b, V07-V09, V10, V13-V13b: PASS; `poc-golden` G3.1-G3.3: PASS |
| `mutual-auth` | PASS | `poc-cilium` C90-C97: PASS; `poc-vm` V90-V102: PASS; `poc-golden` G3.4: PASS |
| `cilium-guard` | PASS | `poc-vm` V06c, V09b-V09c: PASS; `poc-golden` G3.5: PASS |
| `spire-scope` | PASS | `poc-vm` V103: PASS; `poc-golden` G3.6: PASS |
| `nat-relay` | PASS | `poc-nat` N01, N04-N24: PASS |
| `bgp-gateway` | PASS | `poc-bgp` G01-G08, G10-G19: PASS; `poc-golden` G7.1: PASS |
| `down-clean` | PASS | `poc-host` (docker) H10-H11: PASS; `poc-host` (incus) H10-H11: PASS; `poc-lighthouse` P18: PASS; `poc-page` G26b-G27: PASS |
| `participants` | PASS | `poc-participants` S00-S30: PASS; `poc-participants-e2e` E01-E11: PASS |
| `weakness` | PASS | `poc-weakness` (docker) W00-W06: PASS; `poc-weakness` (incus) W00-W06: PASS |
| `kind` | PASS | `poc-kind` K01-K97: PASS |
| `vm` | PASS | `poc-vm` V01-V02, V04b, V06d: PASS |
| `demo-aws` | PASS | `poc-golden` G1.1-G2.7, G3.1-G10.1: PASS |
<!-- regression:end -->

## Golden path conformance (`make poc-golden`, issue #23)

One check per golden rule ([GOLDEN-RULES.md](GOLDEN-RULES.md)), run against a game that is already up: the maintainer's lab or a control plane
a stranger hosts. It builds nothing; it needs the game opened the golden way (`CNI=cilium TAINT=yes`, `./cilium.sh`, `./install-placement.sh`, at
least one `friends` node). `DEP #N` = the check belongs to an issue whose feature is not built yet (listed, never counted as a pass); `SKIP` = the game
lacks what the check needs. Each column is one environment, written by `GOLDEN_ENV="<column>" make poc-golden`.

<!-- golden:begin generated by poc/poc-golden.sh (GOLDEN_ENV=<column>); change the checks, not this table -->
| Rule | Check | What it proves | stranger, AWS (Docker host), 2026-10-28 | lab host (Incus VMs), 2026-10-28 | lab host (Incus VMs, with SPIRE), 2026-10-29 | lab host (Incus VMs, with SPIRE), 2026-11-03 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | G1.1 | the join refuses without --accept-golden-rule (exit 3) and prints rule 1 first | PASS | PASS | PASS | PASS |
| 1 | G1.2 | rule 1 is said in GOLDEN-RULES.md, JOIN.md and the README | PASS | PASS | PASS | PASS |
| 2 | G2.1 | the Kyverno placement policy is Ready and the node trust policy is bound | PASS | PASS | PASS | PASS |
| 2 | G2.2 | every node has a trust level, every friends/public node carries the matching taint, cp is own | PASS | PASS | PASS | PASS |
| 2 | G2.3 | audit: no private pod runs on a node that is not own | PASS | PASS | PASS | PASS |
| 2 | G2.4 | a private pod naming a friends node is REJECTED, and the message names the rule | PASS | PASS | PASS | PASS |
| 2 | G2.5 | a private pod naming a public node is REJECTED, and the message names the rule | PASS | PASS | PASS | PASS |
| 2 | G2.6 | an unlabelled pod is forced to trust=own and runs on an own node | PASS | PASS | PASS | PASS |
| 2 | G2.7 | a shareable pod opted in to friends runs on the friends node | PASS | PASS | PASS | PASS |
| 2 | G2.8 | trust is relative to the owner: a user's private pods run only on that user's own nodes | DEP #9 | DEP #9 | DEP #9 | DEP #9 |
| 3 | G3.1 | Cilium is the CNI: its agent is Ready on every node | PASS | PASS | PASS | PASS |
| 3 | G3.2 | WireGuard is on in every agent, with a peer for every other node | PASS | PASS | PASS | PASS |
| 3 | G3.3 | a capture on the control plane: the canary is in clear only on cilium_wg0, never on nebula1 or the underlay | PASS | PASS | PASS | PASS |
| 3 | G3.4 | mutual authentication: with SPIRE installed, a peer whose node has no SPIRE agent is DROPPED by the policy that lets its authenticated twin in (no answer, 'Authentication required' drops counted), and let in again when the agent is back | DEP #8 | DEP #8 | PASS | PASS |
| 3 | G3.5 | the Cilium agent account on a friends node cannot publish an endpoint of another node, relabel an identity or take another node's pod range (its own endpoints pass) | - | - | - | PASS |
| 3 | G3.6 | the SPIRE agent on joined nodes may only get nodes/pods (its attestor's one call): nodes/proxy, pods, nodes and secrets are refused | - | - | - | PASS |
| 4 | G4.1 | every player has its own join token; no bundle carries the shared server token | PASS | PASS | PASS | PASS |
| 4 | G4.2 | after mesh host burn no registered player's join token is left | PASS | PASS | PASS | PASS |
| 4 | G4.3 | a fresh invite: token lives 8 min at most, pinned to the cluster CA, for the API on the Nebula IP, and it authenticates | PASS | PASS | PASS | PASS |
| 5 | G5.1 | positive control: before the revoke, the lighthouse accepts the throwaway certificate | PASS | PASS | PASS | PASS |
| 5 | G5.2 | mesh host revoke: one command; the fingerprint is on the blocklist of the control plane and the lighthouse | PASS | PASS | PASS | PASS |
| 5 | G5.3 | the lighthouse drops the revoked certificate and refuses every new handshake | PASS | PASS | PASS | PASS |
| 5 | G5.4 | the revoked player's join token no longer authenticates | PASS | PASS | PASS | PASS |
| 5 | G5.5 | revoke is idempotent, and an unknown name is refused (exit 3) | PASS | PASS | PASS | PASS |
| 6 | G6.1 | the API listens on the control plane's Nebula IP only | PASS | PASS | PASS | PASS |
| 6 | G6.2 | outside the mesh the API does not answer; inside it does | PASS | PASS | PASS | PASS |
| 7 | G7.1 | BGP and the maintainer's endpoints: no BGP node config for a node that is not own, the BGP config selects own nodes only, the gateway, Envoy Gateway and cert-manager pods run on own nodes | DEP #13 | DEP #13 | PASS | PASS |
| 7 | G7.2 | a node cannot move itself under the own-only selector: a joined node's credential and any identity that may patch node status are refused when they change a trust label (the host can) | - | - | PASS | PASS |
| 8 | G8.1 | a participant who joins by signed PR gets friends only: own and public are refused by the schema, and the policy says friends (poc/participants.py) | PASS | PASS | PASS | PASS |
| 8 | G8.2 | every public certificate comes from the pool CA and lives at most the lease (pool.yaml) | PASS | PASS | PASS | PASS |
| 9 | G9.1 | every certificate was issued by one of our two CAs and every bundle points at our lighthouse | PASS | PASS | PASS | PASS |
| 10 | G10.1 | every rule 1-9 that is built has a passing check in this run | PASS | PASS | PASS | PASS |
<!-- golden:end -->

## Recipes of TRY-IT.md (issue #25)

Each recipe of [TRY-IT.md](TRY-IT.md) was run as the table says; the run is recorded here and in the matrix of issue #14 ([REQUIREMENTS.md](REQUIREMENTS.md)).

| Recipe | Where | Date | Result |
| :--- | :--- | :--- | :--- |
| 1. Incus VMs (host init, invite, play, label, placement, three pods, revoke, down) | the maintainer's lab host, own Incus project | 2026-10-28 | PASS: `joined`, `placement installed`, `bad-app` refused (`private-cannot-name-a-foreign-node`), `private-app` on `cp`, `shared-app` on `alice`, revoke leaves only `cp`, `VM flow removed` |
| 2. Docker (the same steps, `RUNTIME=docker`) | an Ubuntu 24.04 VM with Docker 29.9 | 2026-10-28 | PASS for every step; **`down` left the player container and the network** (found; fixed in issue #36: `down.sh` removes every container on the network, H11 checks it) |
| 3. kind | WSL2 | earlier (3 runs) | not re-run on 2026-10-28 |
| 4. WSL2 as a player | a fresh Ubuntu 24.04 distro on Windows 11 | 2026-10-28 | PASS twice (see above); as a host: not run |
| 5. A cloud VM (lighthouse with relay; player arm64) | AWS eu-west-1, t3.small and t4g.small, destroyed afterwards, nothing billing checked | 2026-10-28 | not run as one recipe: its parts ran in recipe 6 (lighthouse + relay on amd64, a player on arm64) and in the cloud-VM admission cycle recorded above |
| 6. Mixed: control plane in an Incus VM behind two NATs, lighthouse + relay on a cloud VM, players on a cloud arm64 VM and in WSL2 | as listed | 2026-10-28 | PASS: both players Ready through the relay, placement by trust held (`shared-friends` on the arm64 node, `shared-public` on WSL2, `bad-app` refused), revoke cut both |

## Phase A: it works everywhere

- **A1.** Cilium + WireGuard + SPIRE with the uid fix on the Dell VMs: PASS, two identical runs (`V01-V92`).
- **A2.** A real narrowed Nebula firewall, in `issue.sh` (`FW=narrow` is the default, `FW=open` gives the old any/any). Inbound allows only:
  ICMP, `TCP 6443`, `TCP 10250` (only from group `control-plane`; with Cilium node encryption this holds only toward the control plane, host traffic
  between other nodes rides WireGuard 51871: issue #57), `UDP 51871`, and `UDP 8472` only when flannel is the CNI. Since 2026-10-28
  `6443`, `51871` and `8472` are accepted only from the groups `own`, `friends` and `public` (one rule per group), so the lighthouse, whose certificate
  has only the group `lighthouse`, reaches the hosts with ICMP and nothing else (`poc-host` H02b, `poc-page` G10).
  Re-run: join/host/weakness (flannel, `8472` open) and the Cilium step (no `8472`, no `4240`) pass. New negative checks: `J13` / `V15` / `C14`
  show an unlisted TCP port between two hosts is refused while ICMP and `6443` pass. `tcp/4240` (Cilium health) is not needed: the node
  encryption carries it. `tcp/4250` (the mutual-auth handshake between agents) is not needed either: it rides inside WireGuard.

## Phase B: what was relaxed, now hardened

| Was relaxed | Now | Evidence |
| :--- | :--- | :--- |
| spire-server ran as root | **Done.** Runs as uid 1000. A one-shot root initContainer (`CHOWN`, `DAC_OVERRIDE`, `FOWNER` only) hands the hostPath socket dir to 1000; the pod-level `runAsUser: 1000` is what makes the chart's `cilium-init` sidecar work (see below) | `V93` |
| SPIRE had no persistent datastore | **Done.** A 1 Gi PVC (`spire-data`), `fsGroup: 1000`. Deleting the server pod keeps the same CA bundle and the same registration entries | `V95`, `V96`, `V97` |
| SPIRE server was free to land anywhere | **Done.** Pinned to a node labelled `trust=own` (DESIGN.md section 4.4) | `V94` |
| Nebula firewall any/any | **Done**, see A2 | `J13`, `V15`, `C14` |
| Single CA | **Done for the join path.** Two CAs: *persistent* (offline in real life, may sign `own`, `control-plane`, `friends`, `lighthouse`, not `public`) and *pool* (online, created with `-groups public`: even a stolen pool key can mint only `public` certificates). Every host trusts both. Removing the pool CA from the bundle cuts the public node off and leaves the others untouched | `poc-ca` `B01-B13` |

### SPIRE findings worth keeping

1. **Why non-root needed more than a chown.** The chart's `cilium-init` sidecar reaches the server through `/proc/<pid>/root`. A process with a
   different uid, root included but without `SYS_PTRACE`, gets `Permission denied`. With the server at 1000 and the sidecar at root, no
   registration entry is created and mutual auth silently never works (found on kind, `entries=0`). Same uid for the whole pod fixes it.
2. **The sticky mutual-auth failure: root cause found and fixed (2026-10-21).** Cilium's agents authenticate each other with a TLS handshake on host-to-host
   TCP 4250. That traffic goes through the node-to-node WireGuard (`cilium_wg0`, MTU about 1055), but the host computes its TCP MSS from `nebula1` (MTU 1300), so
   full-size or GSO segments are dropped silently (no ICMP is generated for them) and the SPIFFE certificates (about 1.5 KB) never get through. The auth manager
   then keeps that flow "pending" for ever, without a log line. Whether a run stalls depends on earlier packet sizes on that node pair, which is why it looked
   random (5 of 7 Dell runs with the PVC before the fix; a PVC is not the cause). **Fix:** `advmss 860` on the mesh route of every node (`edge-mesh join`, `up.sh`,
   `vm/up.sh`, only with Cilium). **Proof:** `poc-vm.sh` 10 runs in a row on the Dell VMs, 24 steps each, 0 failures (CPU at most 53 C); an extra guard waits for the
   registration entries and a quiet delegate stream before applying the policy. Not re-run in the fix: the Docker flow was run once after it (23 steps PASS).
   The evidence trail (live cluster: restarting one agent sometimes cured it; a bulk `nc` between the node addresses stalled; `tcpdump` showed the 1248-byte segment
   retransmitted while the small one was acknowledged) is in docs/TROUBLESHOOTING.md.

## Phase C: the golden rule (`poc-placement`)

Nodes: `cp` = `own` (schedulable in this test: the maintainer's machine), `n1` = `friends`, `n2` = `public`; the last two carry the taint
`trust=<level>:NoSchedule` from registration and the label `node-restriction.kubernetes.io/trust`. Policy: `poc/placement/trust-placement.yaml`
(Kyverno `ClusterPolicy`, Enforce, plus a `ClusterRole` so Kyverno can read Nodes) and `poc/placement/node-trust-vap.yaml` (a
`ValidatingAdmissionPolicy` on Nodes).

| Case | Result |
| :--- | :--- |
| Unlabelled pod (private by default), or a private Deployment of 3 | forced to `nodeSelector trust=own`, all on `cp` |
| Private pod that asks for a friends node by `nodeSelector` | silently ends on `cp` (the mutation overwrites the selector) |
| **Private pod with `nodeName` on a friends or public node** | **rejected**: "A private workload may only run on `own` nodes" (Kyverno looks the node's label up with an API call) |
| Private pod that tolerates the `trust` taint, or an `Exists` toleration for everything | rejected |
| Unknown `edge-mesh/sensitivity` value | rejected |
| Shareable + `share-with=friends` pinned to the friends node / `share-with=public` pinned to the public node | Running there |
| Shareable + `share-with=friends` aimed at the public node, or shareable without opt-in aimed at a shared node | stays Pending (Unschedulable) |
| Shareable with hostPath, privileged, `secretKeyRef`, host network, no limits, or a mounted service account token | each rejected |
| Relabel `cp` as `friends` without the taint; remove the taint from `n1` | both rejected by the node-side policy |

Choices and limits:

- `nodeName` bypasses the scheduler, and the PoC's own test pods use it with `tolerations: Exists`; that is why a taint alone is not enough and the
  admission rule exists.
- DESIGN.md says a policy "refuses a Node create without the taint and the label". A kubelet cannot set that label (NodeRestriction), so a create
  without it is normal. The policy therefore enforces the pairing at **label time and on taint removal**, and the join sets the taint at registration.
- System namespaces (`kube-system`, `kyverno`, `cilium-spire`) are excluded: the Cilium and SPIRE agents run on every node by design, so a
  `friends` owner can read the SPIRE agent socket of their own node. Kyverno itself is pinned to `own`.
- Kyverno runs 1 admission replica with `failurePolicy: Fail`; if it is down no pod is admitted. HA is not tested.
- The policy matches `Pod`, so Deployments, Jobs and DaemonSets are covered at pod creation (autogen is off).

## Phase-1 gap check (issues #4-#17, the "MVP phase 1" milestone)

**Verdict (2026-10-29): phase 1 is not complete.** Of the 13 goals (#4-#16): **11 done** (#4, #5, #6, #7, #8, #9, #10, #11, #13, and on 2026-10-28 #14 and #15), **1 partial** (#12: join by signed PR is built and tested as a proof of concept, a first signature from a real participant's fork is still missing), **1 missing** (#16, which is missing by design). What is done is the technical core and the pool's cluster side; what is missing is what turns it into an open service (a first real signed-PR participant, the public request page and the opening).


| Goal (issue) | Evidence | Status |
| :--- | :--- | :--- |
| Step 1: it joins, one bundle and one command, study lab runs, token reuse / expired cert / blocked UDP (#4) | `poc-join` J01-J17, Dell VMs x2 and WSL Docker | **done** |
| Host your own game: init / invite / players / kick / down (#5) | `poc-host` H01-H11 + H02b/H09b/H09c, Dell VMs x2 and WSL Docker; `invite --trust public` run on WSL Docker | **done** |
| Weaknesses of one control plane as data (#6) | `poc-weakness` W00-W06 and W03b, 8 of 8 on the Dell VMs (W03b and the supervised agent: 2026-10-26, one run; W05 had been failing since the agent died on the flannel panic, see TROUBLESHOOTING); numbers in DESIGN.md 13.1 | **done** |
| Revocation in one command (#7) | `J17`: node deleted, cannot reach the lighthouse, does not come back | **done**: `mesh host revoke <name>` is the one command, idempotent, refuses an unknown name, covers pool nodes, and later invites inherit the blocklist; `poc-revoke` R01-R10 passes twice with identical output on WSL Docker and 10 of 10 on the Dell VMs (2026-10-26, one run); the negative test shows `kubectl delete node` alone does not revoke (the machine stays in the mesh); measured 3 to 5 s to lose access |
| A lighthouse on a separate public server (needed by the public demo, #16) | `poc-lighthouse` P01-P18 with P09b, P12b-P12e (23 checks), a Dell VM plays the server | **done on a VM**; a real public server is the maintainer's step in DEMO.md |
| A control plane that stays up, reachable from the internet (the demo's infrastructure, #16) | the maintainer's lab: persistent control plane (systemd, starts with the host) behind a lighthouse on a public server; a visitor from another network reached its API over Nebula on 2026-10-27 | **done for the maintainer's own setup**; admission, the automatic tick and the public page are built (ADMISSION.md, PUBLIC-PAGE.md) but the page is not opened there (#16); the control plane certificate (180 days) is renewed by hand |
| Cilium tunnel + WireGuard, MTU once, mutual auth by policy (#8) | `poc-vm` V01-V102 (33) on Dell VMs, twice with identical output (2026-10-28); V01-V103 (36, V09b/V09c new) PASS on 2026-11-02 and again on the round-2 head (#29); `tests/test_mtu_once.py`; kind and WSL Docker on the earlier checks | **done**: every node a WireGuard peer by key (V06, V06b); the pod MTU derived once from `NEBULA_MTU` (V11 on every node and pod, the unit test keeps a second number out); the deny half: a peer whose node has no SPIRE identity is dropped by the same policy that lets its twin in (V101), and let in once the identity is back (V102); the first attempt's CreateContainerError is fixed and checked on every node (V06d, TROUBLESHOOTING). Found on the way and fixed: the SPIRE agent did not tolerate the `trust` taint (pods on real joined nodes would never authenticate); the Cilium agents' shared token could rewrite any node's WireGuard key (now the CiliumNode guard, V06c), and could publish or take over another node's endpoints, relabel identities and claim another node's pod range (now guarded, V09b, V09c, issue #29). Limit: a joined node can still claim any identity for the traffic it sends, so mutual auth is not evidence against its owner (DESIGN.md 3.3) |
| Per-namespace RBAC and user kubeconfig (#9) | `poc-pool` PL04-PL16, PL09b, PL13b, PL21 and PL23, Dell VMs x2; `test_participant.py`, `test_edge_mesh.py` | **done**: every invite makes `play-<name>` and a kubeconfig of a ServiceAccount token (TokenRequest) that ends with the certificate (the lease), bound by a Role to that namespace, apart from the node credential (PL05, PL08); error matrix rows 6, 7, 8 and 9 with message and exit code (PL16, PL15, PL23, PL10); no secret cluster-wide (or anywhere), no node list, no other namespace (PL10-PL12); the token expires with the lease (PL06), stops working at once when the lease is ended early (PL21) and after the lease (PL23); private pods stay on the player's own node (PL09, PL09b) and players' pods are kept apart by a NetworkPolicy (PL13b). OIDC for persistent users is step 7 (#12), not this |
| Trust levels + Kyverno placement (#10) | `poc-placement` L01-L53 with L52b (31 checks, x2 identical on the Dell VMs 2026-10-28), Dell VMs and WSL Docker: private never on friends/public even with toleration or nodeSelector or `nodeName`; shareable may; a node cannot raise its own label with its kubelet credential (L52); the Kyverno denial message (matrix row 10) | **done** |
| Free 1 h pool and per-IP limits (#11) | `pool.py` and `admission.py` unit tests; the pool CA (`poc-ca`); `poc-admission` A01-A31; `test_admission_auto.py` and `poc-admission-auto` AA01-AA37; `poc-pool` PL01-PL25, Dell VMs x2 | **done** for the cluster side: a join over capacity waits in the FIFO list (AA09, PL03); at the lease end the node, the namespace and the token are gone, the certificate is blocklisted and expired, and the place is reused (AA18, PL22-PL24); a second request from the same address is held while its lease is active and through the cooldown (PL17, PL21, PL24), the rate limit holds (PL18, `test_admission_auto.py`); `X-Forwarded-For` only from the trusted proxy (PL19, unit tests); ResourceQuota enforced, matrix row 11 (PL13); the idle kick (PL20). phase B2, the optional public request page, is built and tested (`test_page.py`, `poc-page`, ADMISSION.md B2); B3 (the opening) is design only and belongs to #16 |
| Signed-PR participants with cosign (#12) | `poc-participants` S00-S30, S09b, S28b (offline, local TEST CA), `poc-participants-e2e` E01-E11 (Dell VMs), `test_participants.py`; CI `participants` (the PR's files, public Sigstore) and `participants-live` (the same verification code on a blob the job signs keyless) | **partial** (2026-10-28): every acceptance criterion has a check (valid passes: S01, E03; other identity: S02, S03, S08, S09, S09b; unsigned or tampered: S05, S06; above the allowed trust: S10, S11, S12, `own` is never issued through a PR; removal revokes: S27, E08-E10, and only the participant's account or the maintainer removes: S16; the fixture's CA is a local TEST CA, refused without its marker: S00, S18). Missing: a signature from a real participant's fork through `sign.yml` (needs a second GitHub account; until then the `participants` checks are not required), a fresh join token on request, renewal under the same node name, the issuer's public key |
| Gateway and BGP on own nodes only (#13) | `poc-bgp` G01-G19 and G09b on Dell VMs with a test FRR router, twice with identical output (2026-10-28) | **done** (refs, not fixes, until the review closes): a node selector (`trust=own`) in the BGP configuration; the pool selects Services by label because its API has no node selector (DESIGN.md section 6); a remote node never announces (no BGP instance G08, cannot opt in G09-G10, the router refuses it G11, no route through it G19); TLS issued from the Gateway by cert-manager (G13, G16); every gateway, backend and cert-manager pod on an own node (G17). The real edge router is the maintainer's step |
| PoC matrix: VM, privileged Docker, WSL2 (#14) | the matrix in [REQUIREMENTS.md](REQUIREMENTS.md) ("Host kind against step": VM, privileged Docker, native WSL2, a cloud VM, kind, macOS, bare metal, each step PASS / FAIL / not possible / not run with the reason); the privileges a joiner needs, each with its refusal; `tests/test_join_refusal.py` (exits 3, 4 and 6, in CI) and J16 / J14 (exits 5 and 7) | **done** (2026-10-28): native WSL2 joined (a distro without Docker Desktop's integration; with it the kubelet cannot start, and the join now says so with exit 7 instead of printing `joined`); a cloud VM (AWS) joined on 2026-10-28; macOS **not run** (no Mac available) and bare metal **not run**, both said so in the matrix |
| The game on AWS with Terraform (#24) | `examples/aws/` ([DEMO-AWS.md](DEMO-AWS.md)), 2026-10-28, two rounds: `apply` (20 resources), a second `plan` says "No changes", `destroy`, then `leftovers.sh` says "OK: nothing left"; the hard lifetime fired by itself at the deadline (the schedule terminated four machines, the fifth powered itself off) | **done** |
| A stranger hosts a control plane, others join (#22) | the AWS example, only the public repository and the guides: `mesh host init` behind a lighthouse on its own VM, an amd64 and an arm64 player in another VPC with nothing open inbound joined with JOIN.md (Ready in about 30 s), placement, the admission cycle (request, approve, join, `reap --name`, kick, blocklist on the control plane and on the lighthouse); every gap found fixed in the guides (section below) | **done** |
| One automated check per golden rule (#23) | `make poc-golden`, the table above: green twice with identical output on the lab host (Incus VMs) and on the stranger's control plane on AWS (Docker host) | **done**: 32 checks (G3.5, the Cilium guard by impersonation, added for #29, and G3.6, the SPIRE agent's narrow role, added for #35; both green on a game opened the golden way), one `DEP` left (G2.8: #9 is merged and `poc-pool` PL09/PL09b/PL13b prove the rule, to be reused here; not done in this change). G3.4 (mutual auth deny half, #8) and G7.1/G7.2 (own-only endpoints, frozen trust labels, #13) reuse what `poc-vm` V98-V102, `poc-bgp` G06-G09b and `poc-placement` L52b prove, through the API alone, so they run against any control plane; G3.4 SKIPs where SPIRE is not installed. G8.1 (#12) reuses the participant schema tests |
| The public opening (#16) | `docs/DEMO.md` (design and runbook only) | **missing by design**: needs the maintainer's explicit OK for each edge change and "open it" to announce the repo (public since 2026-10-27, not announced) |

Beyond the issue list, this round also closed: the narrowed Nebula firewall (A2), SPIRE non-root and persistent (B1, B2), two CAs (B3).
Small gaps found and left as follow-ups: the revocation negative test (#7),
the suites printing `RESULT PASS` when no step ran (CRLF case).

## Stranger test of the guides (2026-10-21)

HOST-YOUR-OWN.md and JOIN.md were followed literally on fresh Incus VMs (host init, invite, a separate VM joined by hand, placement with a rejected pod, revoke,
down). It found and fixed: `RUNTIME` must be exported (otherwise `docker: command not found` and a half-created bundle: invites are now atomic); the VM flow
defaulted to Cilium so the first `poc-host.sh` on a fresh checkout failed (now flannel by default); a join with an expired token printed `joined:` (now exit 7
with a clear message); no `kubectl` and no workload examples (added `poc/kc`, `poc/install-placement.sh` and three example pods); the machine limit
(now `MAX_VMS`, with a clear message); a kicked name cannot be reused. The tool installation commands for a joiner were missing (added).

## Stranger test on AWS (2026-10-28, issue #22)

A cloud account and the public repository only ([DEMO-AWS.md](DEMO-AWS.md)): `git clone` over https on fresh VMs, HOST-YOUR-OWN.md and JOIN.md followed as written,
nothing from the maintainer's lab. Found and fixed: JOIN.md downloaded amd64 binaries only (an arm64 player could not follow it) and did not say where
`edge-mesh` comes from; the lighthouse commands assumed `root@`, while a cloud image logs in as a user with `sudo` (`--ssh "ssh ubuntu@<ip> sudo"`
works as is); a game forgot `CNI` and `TAINT` after `init`, so the timer line of the guide would have approved a flannel bundle without the trust
taint into a Cilium game (now `.state/game.env`, `tests/test_game_env.py`); the host side downloaded amd64 binaries only. Learned: the lighthouse
cannot share a machine with a control plane that runs in a container behind that machine's NAT (it would never see the control plane's public
mapping), so the example gives it its own small VM; the AWS default VPC overlaps the PoC's Docker network; a burned join token keeps authenticating
for up to about 10 s (the API server's token cache). The golden suite's first version ran a second Nebula with a tun device inside the control plane
and cut the game when it stopped (it took the mesh's route); the suite now tries the revoked certificate from a Nebula without a tun device.

## Still relaxed, and why

| Item | Why | Next |
| :--- | :--- | :--- |
| CA keys sit in `.state/ca*` (PoC fixture) | a real deployment keeps the persistent CA offline and the pool key in a protected secret | DESIGN.md decision 5 |
| One control plane, one SPIRE server replica, no HA for Kyverno | PoC scope | phase 2 (CA hierarchy and governance, DESIGN.md section 13) |
| No cross-signing between control planes, no per-host CAs | phase 2 question, not needed for the join path | phase 2 |
| SPIRE agent and Cilium agent run on `friends` and `public` nodes | they must, for the data plane and for identity | confidential nodes (later) |
| Cilium mutual auth is beta | upstream | keep it opt-in per policy |
| The SPIRE agent token on joined nodes may `get nodes/pods`: the pod specs of a node whose kubelet port it reaches directly. Narrowed (#35): no more `nodes/proxy` (pod lists, logs and exec of any node through the API server), `pods` or `nodes` (`spire-agent-rbac.yaml`, `poc-vm` V103, golden G3.6) | the workload attestor needs the local kubelet's `/pods` | the control plane's kubelet does not answer it; another joined node's kubelet does (Cilium node encryption leaves the control plane out, so between other nodes Nebula's port rules do not apply: issue #57); the k3s controller credential reads all pod specs anyway |
| `system:k3s-controller` on every joined machine may patch the status (conditions, capacity, addresses) of any Node and read all pod specs | k3s design | labels and the trust taint are frozen (`node-trust-freeze.yaml`, G09b, L52b); the rest accepted for a node you do not own |
| A joined node can claim any identity for the traffic it sends: tunnel mode trusts the identity in the VXLAN header, it may still create a new identity for labels it chooses, every SPIRE agent may fetch every identity's certificate, it may squat the endpoint name of another node's pod (a denial of service on that pod, V09b records it), and it may pre-claim a free mesh IP as its CiliumNode's InternalIP (V09c records it; issue #58). Narrowed (#29): it can no longer publish or take over an endpoint of another node, relabel, delete, shadow (`0<id>`) or reserve an identity, or take another node's pod range or address, or claim an address outside the mesh (`cilium-node-guard.yaml`, `poc-vm` V09b, V09c) | Cilium's design: one service account for all agents, the identity carried in the packet, SPIRE entries not tied to a node; operator-managed identities break named ports in 1.20.3 (fixed upstream after 1.20.4) | identity policy and mutual auth are a boundary between honest nodes only (DESIGN.md 3.3); operator-managed identities when the fix ships |

## Still to test

- macOS Docker Desktop (no Mac available; REQUIREMENTS.md, the host matrix), bare-metal Linux, Killercoda.
- The relay on the real public lighthouse and its bandwidth there (`poc-nat` measures it on one host).
- Kyverno with a failing admission controller (what a user sees), user DaemonSets, policy exceptions for the maintainer's own gateway pods.
- The signed-PR flow with a real fork: `sign.yml` in a participant's fork against the public Fulcio and Rekor, then `participants.py sync` on the maintainer's host.

## Notes

- **The join token was not one-time (found 2026-10-27 in the review of the admission change):** a k3s bootstrap token authenticates any number of
  machines until it expires or is deleted, and nothing in the flow deleted it; `J14` passed only because the check deleted the token itself. Now the
  issuing side burns it once the node registered (`mesh host burn`, run by `reap`, `players` and `revoke`), the docs say "valid until the node
  registers or it expires", `J14` only lists the players (no manual delete) and `poc-admission` A11-A12 refuse a second machine with a burned token
  (both PASS on the Dell VMs, 2026-10-27, one run each).
- **Node names belong to bundles (2026-10-27, reviews of the admission change):** the node guard (a ValidatingAdmissionPolicy keyed on the issued
  bundle names and their Nebula IPs) and a node password per bundle (pre-made by the host in k3s's own secret) stop a copy of a bundle from
  registering under its own name or another guest's. With both in place `poc-join` 17, `poc-host` 11, `poc-revoke` 10 and `poc-placement` 30 PASS
  on the Dell VMs (one run each, Incus, flannel), and `poc-admission` 30 PASS; the same `poc-admission` on the code before them fails 7 checks.
- **VM clock skew:** a VM clock about 1 s behind made a fresh Nebula cert "not yet valid". `vm/lib-vm.sh` sets the clock before pushing a bundle.
- **Repo hygiene found on the way:** scripts must stay LF (a CRLF `lib.sh` made every step print `command not found` while the suite still
  said `RESULT PASS`); the suites should refuse to print PASS when no step ran (open).
- **Fuller report** (every command and its output): kept by the maintainer outside the repo.

- **The v0.4.0-poc recording (2026-11-15, #90):** `SHOWCASE=<dir> INCUS_PROJECT=<own project> ONLY=poc-console make regression` on the lab host (what `make showcase-console` runs, in a project of its own; the screens copied by hand from `<dir>`) on `4806c85` (`d43096d` on #105, the same code): RESULT PASS, 21 steps (K01, K02, K10-K25 and the story-only KS1-KS3: carol approved from the web console with the plan, the confirm and the job, carol joins and is Ready, panic from the web console expels her). Its filtered screens are `poc/page/whatsnew/v0.4.0-poc/rec/`; the recording was made again on that commit after the reviews (earlier runs on `9d14a86` and `56756ce` also passed with 21).

## Player console and join handoff (#100; 2026-11-16)

On `4bc229e` (the code head; later PR commits only update join documentation), the local `poc-player` suite passed PM01-PM07 and the related unit tests passed. The full local checks passed: 131 tests with 3 skips, 395 PoC tests, and `make pr-check` (6 OK, 0 WARN, 0 FAIL). A Chromium smoke of the actual player page with mocked API responses confirmed the token leaves the address bar, views render safely, host verbs stay disabled, a party invite sends the scoped request, and there are no JS errors.

On srv-t7910, `REGRESSION_RUNTIME=docker-vm INCUS_PROJECT=emesh-player100b ONLY="poc-join poc-vm" make regression` on commit `4bc229e` finished `ALLDONE:0`. `poc-join` passed in Docker inside the disposable VM (17 checks) and in Incus (17); `poc-vm` passed in Incus (36 checks). The generated feature table marks `join: PASS` (including its `poc-vm` proofs V01 and V04). The player status view is intentionally limited to local Nebula and namespace API connectivity; the player identity does not read a cluster-scoped Node or claim its Kubernetes Ready condition.

## Watching on the lab: what the Dell runs found, and the host's watcher (#101, D6; 2026-11-17)

- **Full regression on `dddf9d0`** (`REGRESSION_RUNTIME=docker-vm`, project `emesh-watch101`): every suite through `poc-player` PASS; `poc-doom`
  FAIL on DM12, DM13, DM19 and DM20. The spectator pod was never created: `pod.sh watcher` wrote the port as a bare YAML number and the API
  refuses a command that is not all strings. `poc-participants-e2e`, `poc-page`, `poc-nat`, `poc-bgp`, `poc-vm`, `poc-golden` and `poc-down`
  were SKIP(pool): the storage pool passed 85 % during the run. They have **not** run on this branch.
- **`ONLY=poc-doom`, four runs** (projects `emesh-doom101a` to `d`), each fix on the next commit:
  - `44f76af`: argument quoting fixed; DM19 and DM20 PASS, DM24 PASS; DM25 FAIL because the Doom image name overwrote the VM image variable
    of `lib-vm.sh` (`hostpc` never booted).
  - `124c098`: DM24 to DM26 PASS. DM27 showed the host's spectator reach romero's server through the party (`watch-host has connected`) and then
    fail: its console keys were too short and went to chat.
  - `7c55de8`: **DM24 to DM27 PASS** (D6 end to end: no watcher without an own node; `hostpc` joins as own; `watch-host` without credentials;
    one consent opens nothing; after romero's consent the host's spectator runs on `hostpc`, not the control plane, and the server names it).
    DM12 then failed on its own check `kubectl auth can-i create pods/portforward`, which asks about a pod *named* portforward (yes); the
    subresource is `--subresource=portforward`, which the participant Role does not grant. DM19 failed once on a negative frag count.
  - `71aba03`: the spectator follows with `+spy <player>` on Odamex's command line (no keyboard), DM12 asks `can-i` with the subresource, DM19
    takes negative frags. **`poc-doom` RESULT PASS, 27/27** (`ALLDONE:0`, project `emesh-doom101d`, left behind: nothing). D7 passes
    on the lab for the first time: carmack's spectator on his own node (hostPorts 0), `can-i create pods --subresource=portforward`: no,
    unauthenticated and wrong-token requests 401, changing JPEG frames from the pod's IP on his node, nothing from petersen's node or pod;
    the server names `watch-carmack` once; and D6 again (DM24-DM27, `watch-host` on `hostpc`).
- **The suites the full regression skipped, and `poc-party` again** (`party.py` changed), on `bcb2530` (`REGRESSION_RUNTIME=docker-vm`, project
  `emesh-rest101`, `ALLDONE:0`): `poc-party` 17 PASS, `poc-participants-e2e` 11 PASS, `poc-page` 31 PASS, `poc-nat` 26 PASS, `poc-bgp` 20 PASS,
  `poc-vm` 36 PASS, `poc-golden` 31 PASS (1 DEP), `poc-down` teardown done on Docker and Incus. With the full run on `dddf9d0` and `poc-doom` on
  `71aba03`, every suite of the table has passed on this branch, though not all on one commit. The commits after `bcb2530` touch cluster paths only
  for `poc-doom` (DM28-DM29), the reserved names (`admission.py`, `mesh`, `participants/policy.yaml`) and the player console's watch-start check.
- **DM28-DM29, after the review of #112:** on `ce773b6` DM29 PASS (leave closes the host's party at once, down removes `watch-host`, romero's
  second robot ended cleanly) and DM28 FAIL: its probe pod had a CPU request above its limit, refused by the API before any admission (the
  reviewer's finding). On `ca92e0a` **`poc-doom` RESULT PASS, 29/29** (project `emesh-doom101f`, `ALLDONE:0`): every DM28 refusal is the
  `ValidatingAdmissionPolicy 'edge-mesh-watcher-guard'` itself (nodeName cp; the control plane's toleration; a toleration of every taint;
  shareable), and the plain pod is admitted with trust In [own] AND control-plane DoesNotExist.
- **The host's views (`20b878b`):** `poc-doom` **RESULT PASS, 29/29** and `poc-console` **RESULT PASS, 19/19** (project `emesh-hv101`,
  `ALLDONE:0`). DM27 now runs the host's spectator with `mesh host watch start romero` and reads it the way the host console does:
  `watch status --json --read-only` names it on `hostpc` following romero, and two `watch frame romero` calls return changing JPEGs through the
  API server to the host's own pod (no hostPort). The registry's new watch verbs leave the console suite unchanged.
- **WB05 and the closing steps (`040eb8a`):** `poc-doom` **RESULT PASS, 30/30** (project `emesh-hv102`). DM29 measured the host's
  spectator following romero's robot: **298m of CPU over 20 s** against its limit of 300m (request 200m, as `poc/doom/pod.sh` sets it; the run printed 150m from a fixed string, now read from the pod), so it runs at its limit; at the
  cap the API server refused one more (`exceeded quota: pool, requested: pods=1, used: pods=2, limited: pods=2`). DM30: `watch leave`,
  `watch stop` and `watch down` close it. **Decided (4.2):** the spectator keeps 300m: it feeds a view of 4 frames a second, and
  `watch-host`'s quota (`limits.cpu: 1`) holds three of them at full use; a spectator held at its limit renders fewer frames, never more CPU.
- **Playing in the browser (#102, `76bbf14`):** `poc-doom` **RESULT PASS, 33/33** (project `emesh-showcase060`, the run that recorded
  v0.6.0-poc's What's new). DM31: petersen's own game client on her node (`imagePullPolicy: Never`, no hostPort), the server says she joined.
  DM32: from her node, no secret 401, the console key 400, Enter 400, from carmack's node no answer; the spike's numbers: **key round trip
  31.8 ms, frame round trip 1.8 ms** (median of 10, from her node), 10 frames a second; mean luma difference of the picture **0.07 without
  keys, 10.14 after 1.5 s of ArrowLeft**. DM33: `game stop` and `game start` of romero's server. DM27 also read two changing frames through
  the console daemon; DM29 measured the host's spectator at 286m of its 300m. The earlier run on `838c653` (31/33) failed DM27 and DM32 on
  timing only (fixed: both wait). Through the real consoles on the week demo: Play joined in 6 s; 10 frames a second through the player
  console once it kept the pod's address 3 s (1 a second before); key round trip ~38 ms through the console. **A is playable: noVNC (B)
  is not needed.**

## Since v0.7: each release's own runs

The live page, the panel, driving a robot, renewal and the robots' brains were proven release by release: the suites each change asks for, on the
commit that was merged. The pull request of each has the full evidence, its gaps included; the full table above is older and is not updated by them.

| Release | Suites run on its last code | `poc-doom` |
| :--- | :--- | :--- |
| v0.14.0-poc | `poc-host`, `poc-join`, `poc-revoke`, `poc-admission`, `poc-admission-auto`, `poc-console`, `poc-party`, `poc-page`, `poc-lighthouse`, `poc-nat`: PASS; `poc-golden` and `poc-player` not run ([#193](https://github.com/villadalmine/k8s-lan-party/pull/193)) | 51 of 51 |
| v0.15.0-poc | the same ten suites: PASS (`poc-console` in its second run: K01 got no answer where it asks for a refusal, while the lab's host stalled); `poc-golden` and `poc-player` not run ([#197](https://github.com/villadalmine/k8s-lan-party/pull/197)) | 52 of 52 |
| v0.16.0-poc | none of the others: `poc/mesh` did not change ([#200](https://github.com/villadalmine/k8s-lan-party/pull/200)) | 53 of 53 |
| v0.17.0-poc | every suite that uses the changed scripts, on `56940ee`: poc-host 14, poc-join 17, poc-ca 13, poc-revoke 10 (each on incus and on docker), poc-lighthouse 23, poc-admission 31, poc-admission-auto 37, poc-party 17, poc-console 19, poc-page 31, poc-nat 26 ([#203](https://github.com/villadalmine/k8s-lan-party/pull/203)) | 54 of 54 |
| v0.18.0-poc | on `621a0f7`: poc-join 18, poc-host 14, poc-ca 13, poc-revoke 10 (each on incus and on docker); on `faaab77`, before the last changes to what the robots say and to how a GPU is declared: poc-lighthouse 23, poc-admission 31, poc-admission-auto 37, poc-party 17, poc-console 19, poc-page 31, poc-nat 26 ([#206](https://github.com/villadalmine/k8s-lan-party/pull/206)) | 54 of 54 on `621a0f7`, and on `faaab77` (the recording) |
| v0.19.0-poc | poc-seat 8 on `a4f125a` ([#213](https://github.com/villadalmine/k8s-lan-party/pull/213)); poc-page 31 on `376bdc5` ([#212](https://github.com/villadalmine/k8s-lan-party/pull/212)); the others not run: joining, the consoles and `poc/mesh` did not change | 54 of 54 on `a4f125a` |
| v0.20.0-poc | on `2b3d355`: poc-join 18 (on incus and on docker), poc-player 7 ([#220](https://github.com/villadalmine/k8s-lan-party/pull/220)); poc-seat 8 on `2e963b2`, and poc-player 7 on `4188162` ([#216](https://github.com/villadalmine/k8s-lan-party/pull/216)); the others not run: of what they use, only where `edge-mesh` looks for the player's kubeconfig changed | 55 of 55 on `2b3d355` |
| v0.21.0-poc | on `849ea52`: poc-agones 11, with Cilium and again with flannel; on `3a08e6d`, before the last change to `live auto`, which none of these uses: poc-join 19, poc-host 14, poc-revoke 10 (each on incus and on docker), poc-lighthouse 23, poc-admission 31, poc-admission-auto 37, poc-party 17, poc-console 19, poc-page 31 ([#223](https://github.com/villadalmine/k8s-lan-party/pull/223)); poc-player 7 on `b6871ca` ([#222](https://github.com/villadalmine/k8s-lan-party/pull/222)) | 55 of 55 on `849ea52` |
| v0.22.0-poc | on `e6c7f76`: poc-llm 11, poc-join 19 (on incus and on docker); on `82b7cc2`, before the last gateway review fixes: poc-host 14, poc-revoke 10 (each on incus and on docker), poc-lighthouse 23, poc-admission 31, poc-admission-auto 37, poc-party 17, poc-console 19, poc-page 31 ([#225](https://github.com/villadalmine/k8s-lan-party/pull/225)) | 56 of 56 on `107af5e` ([#226](https://github.com/villadalmine/k8s-lan-party/pull/226)), including DM56, and the recording |
