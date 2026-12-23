---
tipo: runbook
id: k8s-lan-party-host-your-own
version: 0.6.0
fecha_alta: 2026-10-21
fecha_ultimo_cambio: 2026-11-04
categoria: plataforma
dueno_agente: casa-orquestador
pieza: k8s-lan-party
meta: ../meta.yml
depende_de: [docs/REQUIREMENTS.md, docs/DESIGN.md, poc/mesh, poc/issue.sh, poc/admission.py, poc/pool.yaml]
lo_usan: [README.md, docs/JOIN.md, docs/DEMO.md, docs/DEMO-AWS.md]
docs: [docs/TROUBLESHOOTING.md, docs/GOLDEN-RULES.md, docs/ADMISSION.md, docs/PUBLIC-PAGE.md]
scripts: [poc/admission.py, poc/poc-admission.sh, poc/poc-admission-auto.sh, poc/mesh, poc/kc, poc/issue.sh, poc/revoke.sh, poc/install-placement.sh, poc/up.sh, poc/vm/up.sh, poc/poc-host.sh, poc/poc-ca.sh, poc/poc-revoke.sh, poc/poc-placement.sh, poc/poc-nat.sh, poc/lighthouse-vps.sh, poc/gateway.sh, poc/vm/poc-bgp.sh, poc/cilium-node-guard.yaml, poc/node-trust-freeze.yaml]
runbooks: []
tags: [host, lan-party, ca, invite, revoke]
---

# Host your own game

The LAN-party host guide: run your own lighthouse and control plane, create the CAs, hand out join bundles, open a pool, place workloads by trust, revoke.

**Tested by following this guide literally, 2026-10-21, on Incus VMs** (an Ubuntu 26.04 host with Incus 6.0.5, Ubuntu 24.04 guests with kernel 6.8):
host init, invite, a friend's machine joining by hand with [JOIN.md](JOIN.md), the placement policy with a rejected pod, revoke, shut down. The Docker
variants were run earlier on WSL2 (Docker 29) and are marked **[docker]**. Where something is not tested it says **[not tested]**.

**What you will have at the end:** a control plane and a lighthouse of your own, a friend's machine joined to it over an encrypted mesh, a policy that keeps
your private workloads off other people's machines, and one command that throws a participant out.

**Time and cost:** about 30 minutes the first time (a few minutes for each machine to come up, most of it downloads), nothing to pay: no cloud, no account. It
needs a Linux machine with Incus (or Docker) and roughly 9 GiB of free RAM for three machines (the lighthouse 1 GiB, the control plane 3 GiB, each node 3 GiB).

**No machine of your own?** [DEMO-AWS.md](DEMO-AWS.md) runs this guide on AWS with Terraform (a lighthouse, a host, an amd64 and an arm64 player, a hard
lifetime): accessible, and not the most sovereign, because AWS owns that hardware.

Read [REQUIREMENTS.md](REQUIREMENTS.md) first. Every command below runs from the repository's `poc/` directory.

```mermaid
flowchart LR
  H["you (host)"] -->|"mesh host init"| LH["lighthouse"]
  H --> CP["control plane, API on the Nebula IP only"]
  H -->|"mesh host invite"| B["bundle: cert + config + join token"]
  B -->|"sent privately"| P["friend: edge-mesh join"]
  P -->|"Nebula UDP 4242"| LH
  P --> CP
```

## 0. Pick how the machines run, once per shell

Every tool in `poc/` reads the environment variable `RUNTIME`:

```bash
export RUNTIME=incus        # machines are Incus VMs (Linux host with Incus, no Docker needed)
# export RUNTIME=docker     # machines are privileged containers (the default; needs Docker)
```

Forgetting it on a host without Docker gives `docker: command not found`. Use `./kc` wherever a guide says `kubectl`: it runs the right kubectl for your
runtime. At most **4 machines** run at once by default (`MAX_VMS`); kick someone before inviting a fifth.

Smoke test the toolchain first (about 6 minutes, cleans up after itself):

```bash
./poc-host.sh               # 11 checks, all PASS
```

## 1. Open your game: the CAs, the lighthouse, the control plane

```bash
./mesh host init            # prints "host up" after a few minutes
./kc get nodes              # the control plane, Ready
```

Run `TAINT=yes ./mesh host init` if you will use trust-based placement (section 5): every player's node then registers with the
trust taint. `init` records `RUNTIME`, `CNI` and `TAINT` in `.state/game.env`, and every later `mesh` and `kc` command of this game (an invite,
an approval, the timer of section 2) uses them; an invite with another `CNI` or `TAINT` is refused (exit 2).

This creates, in `poc/.state/`:

| Path | What | Treat it as |
| :--- | :--- | :--- |
| `ca/ca.key`, `ca/ca.crt` | the **persistent CA**: signs `own`, `control-plane`, `friends`, `lighthouse`; it **cannot** sign `public` | the crown jewel. Keep it offline in a real deployment (DESIGN.md decision 5): copy it to a password manager and delete it from the host |
| `ca-pool/ca.key`, `ca-pool/ca.crt` | the **pool CA**: created with `-groups public`, so it can only ever mint `public` certificates | online by design (an automatic issuer uses it); the group limit is what contains a leak |
| `bundles/lh`, `bundles/cp` | the lighthouse and control plane identities | |
| `blocklist` | fingerprints of everyone you revoked | new bundles start with it already applied |

Look at the CAs:

```bash
.cache/nebula-cert print -path .state/ca/ca.crt        # groups: control-plane, friends, lighthouse, own
.cache/nebula-cert print -path .state/ca-pool/ca.crt   # groups: public
```

**Back up `.state/ca/ca.key`.** If you lose it you must re-issue every player.

## 2. Invite a friend (persistent CA)

```bash
./mesh host invite alice --ttl 2h --trust friends
```

The output names the bundle directory (`.state/bundles/alice`). It holds the player's Nebula key and certificate, the CA bundle (both CAs), a `config.yml`
with the narrowed firewall, and `join.env` with a **k3s join token valid for 8 minutes** (`TOKEN_TTL=5m ./mesh host invite ...` makes it shorter; longer
than 8 minutes is refused, see ADMISSION.md "the life of a name"). A k3s
token is **not one-time** by itself: any machine holding it can register until it expires or is deleted, so once the node registered the host burns it
(`./mesh host burn`; `players`, `reap` and `revoke` do it too). `join.env` also carries the node's **node password**: the host stores its hash in
`kube-system/<name>.node-password.k3s` when it invites, so only this bundle can register this node name. Send it privately; the friend has to run the join
inside those 8 minutes (or you invite again under a **new name**: a name can be used once, even after a kick). The shared `K3S_TOKEN` is never given out.

**While an invite is open, rewrite the node guard every minute** (a security requirement, not a convenience): k3s drops the node password of a name
nobody took 10 minutes after the invite, and only a guard rewrite between the token's death (8 minutes at most) and then keeps somebody else's token
from taking the name. `reap` (and `burn`, `players`, `invite`, `revoke`) rewrite it. From a timer, on the machine that holds the state:

```bash
# crontab -e   (every minute; RUNTIME, CNI and TAINT come from .state/game.env)
* * * * * cd /path/to/k8s-lan-party/poc && ./mesh host reap >/dev/null 2>&1
```

`invite` prints a note when nothing rewrote the guard in the last 90 seconds. Without the timer the gap is known and small: it needs a name issued but
not joined for over 10 minutes, another visitor holding a token that still works at that moment, and no `mesh host` command in between
([ADMISSION.md](ADMISSION.md), "the life of a name").

`--ttl` is the certificate lifetime (days for friends, `1h` for a demo). `--trust` accepts `friends` or `public`; `own` is for your own machines and is issued
by hand (`./issue.sh <name> <ip> own 24h`).

Your friend follows [JOIN.md](JOIN.md) on their machine. To simulate a friend on the same host:

```bash
./mesh play alice           # creates the machine (a VM or a container) and runs `edge-mesh join` in it
./mesh host players
# PLAYER   READY  CERT-EXPIRES
# alice    True   2026-10-21T14:30:42+02:00
```

Tested [dell]: a separate VM set up by hand from JOIN.md alone joined and showed Ready here.

## 3. Open a pool slot (pool CA)

A pool participant is `public`: admitted by your admission (by hand today, below), short lease, nothing persistent.

```bash
./mesh host invite pat --ttl 1h --trust public
```

`issue.sh` signs it with the **pool CA** (verified: the certificate's issuer is the pool CA's fingerprint, [docker] and [dell]). The two CAs' separation has its
own proof, which builds a cluster of its own (run it **after** `./mesh host down`, it starts by deleting whatever is running):

```bash
./poc-ca.sh                 # 13 checks: the pool CA cannot mint own/friends certs; removing the pool CA cuts only the pool
```

### Strangers, one hour at a time: admission with manual approval

To let people you do not know in, without handing out bundles one by one by feel, use the waiting list. Its limits are in `pool.yaml` (2 places, 1 h
each, a pause of 1 h and at most 2 leases a day per person); [ADMISSION.md](ADMISSION.md) explains every rule; the automatic version is below.

```bash
./mesh host request alice --ip 198.51.100.10 --note "from the chat"   # alice: waiting, position 1 of 1 [added]
./mesh host waitlist                    # the list in order; "deferred" = in cooldown or over the daily cap, with the time
./mesh host approve                     # the first eligible one: a public bundle that lives exactly the lease, an 8 min join token
# approved alice (public) until 2026-10-27T16:02:11Z; bundle: .../.state/bundles/alice
./mesh host leases                      # who has a place and how long is left
./mesh host admission-status            # one line: slots 1/2 used | 0 in the list | next to end: alice in 59m40s
./mesh host reap                        # expel every lease that ended (kick + blocklist) and free its place; again: "reaped 0"
./mesh host reject bob --reason "..."   # take a request off the list
./mesh host party                       # LAN party mode (DESIGN.md 14.2): every consent between players and its state (active, waiting, refused, off)
./mesh host party reconcile             # open what both players agreed to, close the rest (the tick and every kick run it too)
./mesh host party end alice bob         # end a party: both consents deleted, its NetworkPolicies removed; `parties: 0` in pool.yaml turns the mode off
```

Run `reap` from a timer **every minute** (the crontab line of section 2): it frees the place of an hour that ended even when you are away, and it is
the node guard's refresh, which is a security requirement while a name waits to join. `approve` refuses with exit 5 when both places
are taken (it says which lease ends next) and with exit 4 when nobody in the list is eligible yet. To close admission: `slots: 0` in `pool.yaml` and
`./mesh host reap --all`. `./poc-admission.sh` proves the whole cycle on Incus VMs (31 checks, among them a second machine refused with a burned token, a non-cooperative copy of a bundle refused by the node guard, and another guest's name refused by its node password; [dell]); it builds its own cluster, so run it after
`./mesh host down`.

### The automatic pool (B1): your timer runs it

The same list and the same limits, without you approving each place: a **tick** approves the first eligible requests while a place is free, puts each
bundle in an outbox, warns 5 minutes before the end, expels at the end and promotes the next one. Requests are still yours to enter (`mesh host request`,
by hand or from your own bot) and the bundle is still yours to deliver. The public page that does both, for a pool open to strangers, is optional:
[PUBLIC-PAGE.md](PUBLIC-PAGE.md) (do you need it, how to put it on your server, the puller's timer).

```bash
./mesh host auto status                 # auto: off | panic: off | slots 0/2 used | 0 in the list ... (off by default)
./mesh host auto on                     # from now on the tick approves; `auto off` stops approvals, expiry always runs
./mesh host auto --once                 # one tick (your timer runs this every minute): tick: auto on | expelled 0 | approved 1 | ...
./mesh host bundle alice                # .state/admission/outbox/alice.tar.gz (0600) and the join line to send with it
./mesh host admission-metrics           # Prometheus textfile: slots, leases, the list, events per type, the last tick
./mesh host panic                       # abuse: auto off, slots 0, every lease expelled now; `panic --clear` reopens (auto stays off)
tail -f .state/admission/events.jsonl   # every fact, one JSON line: request, approved, bundle_ready, expiring, expelled, panic ...
```

**Your bot hears every event** if you point `ADMISSION_NOTIFY_CMD` at a command of yours: it is called with two arguments, the type and a short summary
(`approved "alice: approved automatically (public) until 2026-10-27T16:02:11Z"`), never through a shell, without IPs (`ADMISSION_NOTIFY_IP=1` adds
them), keys or tokens. If it fails the tick goes on; the event stays in the log. The repository knows no chat service: the command is yours.

**The live page does not need this timer** (#152): its own unit, `mesh host live auto`, keeps the house match, the parties and the
players' views moving by itself and never expels anyone ([LIVE-PAGE.md](LIVE-PAGE.md), "What runs on its own"). This timer is admission:
it expels, and an expel removes the player's machine.

**The timer** (the repository has no loop of its own). Every tick starts with `mesh host burn`, which rewrites the node guard, so this one timer
every minute is also the guard refresh of section 2, with auto on, off or in panic (no separate `reap` timer is needed while it runs). A tick that
cannot read its ledger or its switch exits 1 before the burn: alert on `emesh_admission_last_tick_timestamp_seconds`, or keep the `reap` line too. A systemd unit and timer, every minute, as
the user that owns the clone:

```ini
# /etc/systemd/system/emesh-admission.service
[Unit]
Description=edge-mesh admission tick (mesh host auto --once)
[Service]
Type=oneshot
User=<your user>
WorkingDirectory=<the clone>/poc
Environment=RUNTIME=incus
Environment=ADMISSION_NOTIFY_CMD=<your notify command>
# the tick never goes through the host console (docs/CONSOLE.md): expiry must not depend on its daemon
Environment=EMESH_DIRECT=1
ExecStart=<the clone>/poc/mesh host auto --once
ExecStopPost=/bin/sh -c './mesh host admission-metrics > /var/lib/node_exporter/textfile/emesh_admission.prom.tmp && mv /var/lib/node_exporter/textfile/emesh_admission.prom.tmp /var/lib/node_exporter/textfile/emesh_admission.prom'

# /etc/systemd/system/emesh-admission.timer
[Unit]
Description=edge-mesh admission tick, every minute
[Timer]
OnCalendar=*-*-* *:*:00
AccuracySec=5s
Persistent=true
[Install]
WantedBy=timers.target
```

`sudo systemctl daemon-reload && sudo systemctl enable --now emesh-admission.timer`; `journalctl -u emesh-admission` shows each tick's line. Or cron:
`* * * * * cd <the clone>/poc && EMESH_DIRECT=1 RUNTIME=incus ADMISSION_NOTIFY_CMD=<your command> ./mesh host auto --once >>/var/log/emesh-admission.log 2>&1`.
Two ticks at the same moment are safe (one lock). Alert on `emesh_admission_last_tick_timestamp_seconds` older than a few minutes: without the tick
nothing expels at the hour (the certificate still expires). `./poc-admission-auto.sh` proves the whole automatic cycle on Incus VMs (37 checks; [dell]);
like the other suites it builds its own cluster, so run it after `./mesh host down`.

**The pool's cluster side** (issues #9, #11): every invite also makes the player's namespace `play-<name>` (Pod Security restricted, quota and limits
from pool.yaml) and a kubeconfig in the bundle that works there only, until the invite's `--ttl` ends (so `--ttl` is at least `11m`: the token API's minimum is 10 minutes and the invite takes some seconds); `kick` deletes the
namespace, and the tick expels a lease whose node stays missing, NotReady or without a workload for `idle_kick_seconds`. `./poc-pool.sh` proves it
(30 checks; [dell]). **Not built:** the opening: ADMISSION.md section B3. The public page for a pool open to strangers is optional and built: [PUBLIC-PAGE.md](PUBLIC-PAGE.md). Without
`reap`, a "1 h slot" is still a 1 h certificate: when it expires Nebula closes the tunnel (`disconnect_invalid: true`) and the node goes NotReady.

## 4. Who is in, and the one command that revokes

```bash
./mesh host players
./mesh host hardware        # each machine's CPU, memory and declared NVIDIA GPU: the player's word, never a permission
./mesh host revoke alice    # the one command
./mesh host kick alice      # the same, plus cordon, drain and removing the machine you simulated
```

`revoke` puts the certificate fingerprint on the Nebula **blocklist** of every host, reloads them and deletes the node object. It is idempotent (run it twice,
nothing breaks, nothing is listed twice), refuses an unknown name (exit 3), and works for pool nodes too. Players invited later start with the blocklist
already applied. Deleting the node alone (`kubectl delete node`) is **not** a revocation: the machine stays inside the mesh. `./poc-revoke.sh` proves all of
this ([docker], 10 checks, two identical runs; it measured 3 to 5 seconds from the command until the node could not reach the lighthouse). Tested [dell] from
this guide: revoke of a joined node, then `./kc get nodes` no longer lists it.

## 4b. The host console: one API, the CLI and a web page

Everything above is `./mesh host ...` in a shell. The host console ([CONSOLE.md](CONSOLE.md), v0.4.0) puts one local API in front of the
same verbs, so a terminal, a web page and later a chat bot go through the same checks, the same lock and the same audit log. It is optional:
without it every command works as before.

```bash
./mesh host console                          # the daemon in the foreground (a unix socket for your user only)
./mesh host console --web 127.0.0.1:8090     # the same, plus the web console on the loopback
./mesh host console url                      # a link with a fresh token (the old one stops working)
```

- **The CLI does not change.** With the daemon running, `./mesh host kick alice` typed in a shell goes through it: you see the same output
  and get the same exit code, and the action is in `.state/console/audit.jsonl`. The timer's tick and `panic` never go through it, so a
  lease still ends, and panic still works, with the daemon stopped. `EMESH_DIRECT=1` runs a command directly.
- **The web console** listens on the loopback only. From your laptop, open an SSH tunnel with the same port on both ends, then the link:

  ```bash
  ssh -N -L 8090:127.0.0.1:8090 you@your-host &
  ssh you@your-host 'cd <the clone>/poc && ./mesh host console url'
  ```

  Its tabs are Status, Queue, Leases, Pool, Public page, Players, Parties, Events, Audit and Metrics, with an Actions section and a button per action.
  Pool groups capacity, leases and the queue; Players checks activity; Public page shows the puller's last local observation and its age,
  or unknown before a successful observation. It never controls the page's switch. Kick, revoke and ending
  one lease show their plan and ask you to type the name; ending every lease asks for `all`; panic is one click. It cannot invite,
  approve with `--trust friends`, sign with the persistent CA or read a private key: those verbs are shown disabled with the command to type in your shell.
- **As a service:** `poc/console/deploy/emesh-console.service` (copy it, fill in your user and the clone, and put the variables the engine
  reads in it: with the daemon running, the engine runs with the unit's environment, not your shell's). Its active `ExecStart` starts
  the socket only; for the web console use the commented `ExecStart` with `--web 127.0.0.1:8090` instead.

![The web console's status view](images/console-status.png)

**The house's match, from the shell.** It needs a machine of your own joined with trust `own` (not the control plane), with the game's image built (`poc/doom/build.sh`) and
imported on it: [LIVE-PAGE.md](LIVE-PAGE.md) has the steps. With the house started (`./mesh host house init`, `start`, `open`), these are the verbs for its robots; each is
explained in [ROBOT-BRAINS.md](ROBOT-BRAINS.md):

```bash
./mesh host bots                                      # each robot: its brain, its level, its frags
./mesh host bot-profile robot-a tactical normal       # another brain or difficulty
./mesh host talk on --url https://<your model>/v1 --model <name> --key-file ~/.talk-key   # they talk (then: talk run)
./mesh host talk gore robot-b                         # that one insults its rivals; none = nobody. /live may show it
```

## 5. Trust levels and the golden rule (Kyverno)

Placement by trust needs the nodes to carry the trust taint (the `TAINT=yes` of section 1: the join then registers the node with `trust=<level>:NoSchedule`).
After the join **you** label the node, because a kubelet cannot set that label:

```bash
./kc label node alice node-restriction.kubernetes.io/trust=friends
```

Install Kyverno (pinned to your own node) and the two policies, then make the control plane an `own` worker for the test (it is tainted by default):

```bash
./install-placement.sh                                            # a few minutes; ends with "placement installed"
./kc taint node cp node-role.kubernetes.io/control-plane:NoSchedule-
./kc create namespace demo
```

Three pods to try. `private.yaml` has no label: **private by default**, it may only run on your own nodes. `shared.yaml` opts in to friends' nodes. `bad.yaml`
tries to bypass the scheduler with `nodeName`. Save each as its own file:

```yaml
# private.yaml
apiVersion: v1
kind: Pod
metadata: {name: private-app, namespace: demo}
spec:
  containers: [{name: c, image: busybox:1.36, command: ["sleep","3600"]}]
```

```yaml
# shared.yaml
apiVersion: v1
kind: Pod
metadata:
  name: shared-app
  namespace: demo
  labels: {edge-mesh/sensitivity: shareable, edge-mesh/share-with: friends}
spec:
  automountServiceAccountToken: false
  nodeSelector: {node-restriction.kubernetes.io/trust: friends}
  containers: [{name: c, image: busybox:1.36, command: ["sleep","3600"], resources: {limits: {cpu: 50m, memory: 32Mi}}}]
```

```yaml
# bad.yaml   (alice is a friends node)
apiVersion: v1
kind: Pod
metadata: {name: bad-app, namespace: demo}
spec:
  nodeName: alice
  containers: [{name: c, image: busybox:1.36, command: ["sleep","3600"]}]
```

```bash
./kc apply -f - < private.yaml
./kc apply -f - < shared.yaml
./kc apply -f - < bad.yaml          # REJECTED: "A private workload may only run on `own` nodes"
./kc -n demo get pods -o wide
# private-app  Running  cp       <- your own node
# shared-app   Running  alice    <- the friend's node, because it opted in
```

Tested [dell], exactly this: the first two ran where shown and the third was rejected with that message. The complete matrix (30 checks, 14 of them negative)
is `./poc-placement.sh` [dell] [docker]; it builds its own cluster, so run it after `./mesh host down`. Pods in `kube-system`, `kyverno` and `cilium-spire` are
exempt (the Cilium and SPIRE agents must run on every node).

## 6. Encrypted pod network and mutual auth (Cilium, SPIRE)

```bash
./vm/poc-vm.sh              # [dell]  Cilium tunnel + WireGuard over Nebula, SPIRE non-root with a PVC, mutual auth allows and denies (34 checks); builds its own cluster
./kind-cilium.sh            # [kind]  the same checks without Nebula
```

To run a game with Cilium instead of flannel, set `CNI=cilium` before `init` (later commands inherit it), then run `./cilium.sh` and `MUTUAL=yes ./cilium.sh`. Read
[TROUBLESHOOTING.md](TROUBLESHOOTING.md) first: mutual auth is beta and has one known trap (the "sticky failure"), fixed in the PoC by a small MSS on the mesh route.
`cilium.sh` also applies `cilium-node-guard.yaml`: every Cilium agent shares one service account, and without the guard the owner of any joined node could
use the token he finds on his disk to rewrite another node's WireGuard key, claim its addresses or pod IPs, or remap identities. The four policies and
what each refuses are in DESIGN.md section 3.3 (the table). Mutual auth proves that the peer node got a certificate from your SPIRE; it does
not protect a workload from the owner of a node that joined (DESIGN.md section 3.3).

## 6b. Your endpoints: gateway, TLS and BGP on your own nodes only

BGP is optional, and there are alternatives without it: [NETWORKING.md](NETWORKING.md) (layers, BGP explained, what to use instead, the AI gateway).

```bash
./vm/poc-bgp.sh             # [dell]  Envoy Gateway + cert-manager on own nodes, BGP from own nodes only to a test FRR router (20 checks); builds its own cluster
```

On your own game (Cilium with `BGP=yes ./cilium.sh`): `ROUTER_IP=<your router> OWN_IP=<your own node's address on its network> ./gateway.sh bgp`, then
`./gateway.sh install`. The BGP configuration selects nodes labelled `trust=own`, so a joined node never gets a BGP instance; on your router, list only
your own nodes as neighbours (a joined machine whose owner speaks BGP to it must get no session). A neighbour address alone can be spoofed on a shared
segment: on the real router also set a session password and GTSM (`ttl-security hops 1`) for each neighbour (the test router keeps the bare address, it is a
throwaway). `up.sh` also applies `node-trust-freeze.yaml` (only your admin credential can change a node's trust labels or taint: without it any joined
machine could relabel nodes through k3s's own controller credential); on a control plane you built by hand, apply it before the first node joins. Swap the test CA in `gateway/gateway.yaml` for your
ACME issuer. `gateway.sh router` is the test router only (an Incus container): never point it, or the suite, at your real router.

## 6c. What expires, and when (#162)

Everything in the mesh has an end: the two CAs (a year), every node's mesh certificate (what you or the pool gave it: a friend's
invite 2 h by default, a pool place its lease, your own machines what you chose), and every lease. When a node's certificate ends,
the node leaves the mesh: its Kubernetes node goes NotReady and its pods stop. That is what took a week-long demo off the air on
2026-12-05, with no warning.

```bash
./mesh host expiries            # KIND NAME ENDS LEFT, soonest first: ca, node (lh and cp included), lease
./mesh host expiries --json     # the same, for a script; the panel reads it (soonest_expiry_hours: certificates only)
```

The admission tick (`mesh host auto --once`, from your timer) writes an `expiring` event for each certificate a day before its end
(`cert_warning_seconds` in pool.yaml, default 86400), once per end: your own machines', a friend's invite, the lighthouse's, the
control plane's, the CAs'. A pool player's certificate ends with its lease, so the lease's own `expiring` (5 minutes before) says it
instead. A revoked or expelled node (its certificate on the blocklist) and a node whose certificate ended more than a day ago (it
left; its bundle is kept so the name stays taken) are not listed; the lighthouse, the control plane and your own machines always are,
expired or not. `live auto` (the live page on its own) never runs the tick, so it does not warn: a host that runs only `live auto`
reads `mesh host expiries` or the panel's `soonest_expiry_hours`. With
`ADMISSION_NOTIFY_CMD` set, that event reaches you like the others.

**Renew a node in place (#163).** Before the end, sign the node's same key again for a new end; nothing is rebuilt and no key moves:

```bash
./mesh host renew hostpc --for 720h --push   # a machine you reach yourself (your own, the lighthouse, the control plane): installed now
./mesh host renew romero --for 720h          # a friend's machine: the certificate waits in play-romero; on it: sudo edge-mesh renew
```

The host reads the certificate it already keeps, signs the same public key with the CA that issued it (same name, address and groups),
keeps the old one next to it (`bundles/<name>/host.crt.<old end>`) and replaces it. On the machine, `edge-mesh renew` installs it,
reloads Nebula and checks two things: Nebula's own word (it refuses a certificate whose key is not this machine's: `Could not load client
cert`) and that the lighthouse is still reached; otherwise it puts the old certificate back. Nebula does not check its own certificate
against its CA on a reload, so install only what your host gave you. A pool place is not renewed: its certificate ends with its lease.
A revoke blocks every certificate a renewal replaced too. A lighthouse on a separate server (lighthouse-vps.sh) is renewed there by hand:
copy the new `bundles/lh/host.crt` to it and reload Nebula. The whole procedure, with backup and rollback: [runbooks/renew.md](runbooks/renew.md).

## 7. End the game

```bash
./mesh host down            # removes every machine, the network and the state (the CAs too: back them up first)
```

## A public lighthouse on a separate server

By default the lighthouse sits next to your control plane. To let people **outside your network** join, the lighthouse needs a public UDP address
(4242). It is the only thing that has to be public: the CA key and the Kubernetes API stay with you (the API listens on its Nebula IP only, `H02`).
A small VPS is enough. `poc/lighthouse-vps.sh` installs it and keeps it in step with your CA.

```bash
# on the machine that holds your CA (poc/.state/ca) and the server's ssh key; it does all three phases
poc/lighthouse-vps.sh install play.example.org --ssh "ssh -i ~/.ssh/server_key root@203.0.113.7"
# a cloud image logs you in as a user with sudo: --ssh "ssh ubuntu@203.0.113.7 sudo" (tested on AWS, DEMO-AWS.md)
# open udp/4242 on the server's firewall (that is yours; nothing else is needed besides ssh), then bring up the game with that lighthouse:
RUNTIME=incus PERSIST=1 poc/mesh host init        # with Docker: RUNTIME=docker poc/mesh host init (PERSIST is Incus only); no lh machine is created
poc/lighthouse-vps.sh verify --ssh "ssh -i ~/.ssh/server_key root@203.0.113.7"
```

What the three phases do, and why they are separate commands:

| Phase | Runs where | What it does |
| :--- | :--- | :--- |
| `prepare <host> --ssh ...` | where the server's ssh key is | installs `nebula` (pinned version, `sha256` checked against the release), makes the lighthouse key **on the server** and writes `lh.pub` |
| `sign <host> lh.pub` | where the CA is | signs that public key (group `lighthouse`, 180 days by default; `--duration` changes it) into `.state/bundles/lh`. The private key never leaves the server |
| `deploy --ssh ... [bundle-dir]` | where the server's ssh key is | pushes `ca.crt`, the certificate and the config, installs the systemd unit, starts or reloads it, and waits until it is active |

The machine that runs `mesh` keeps needing that ssh access: `revoke` pushes the new blocklist through it, also when a timer runs `reap`. Give that
machine a key of its own, authorized on the server, rather than relying on an agent forwarded from your PC. `install` runs the three in a row when one machine has both the CA and the ssh key; otherwise run `prepare` where the key is, copy `lh.pub` to the CA machine,
`sign`, copy `.state/bundles/lh` back and `deploy`. Every phase is idempotent (a second run prints no `changed:` line, `P03`, `P06`, `P08`). After `mesh host revoke`,
`lighthouse-vps.sh sync --ssh ...` pushes the new blocklist to the server (revoke does it itself; when it cannot reach the server it still revokes everywhere else and ends with exit 5, saying the lighthouse still lacks the blocklist: `N26`; `P16`/`P17`). `remove` stops the
service and deletes its keys and config.

`PERSIST=1` is for a game people keep joining: nebula and k3s of the control plane become systemd services, the VM starts with the host (`boot.autostart`), and the
control plane's and the local lighthouse's certificates last 180 days instead of one (`CP_CERT_DURATION` and `LH_CERT_DURATION` change them; an external lighthouse keeps the duration `lighthouse-vps.sh` gave it). **Renewing that certificate before it ends is not automated yet.**
**A second game next to the PoC tests.** Every PoC suite starts with `down.sh`, which deletes every `emesh-*` machine of its Incus project **and its state
directory** (the CA keys, the bundles, the blocklist, `lighthouse.env`). So a game people keep joining gets its own Incus project, its own subnet **and its own
state directory** (`EMESH_STATE`, default `poc/.state`; `tests/test_poc_state_dir.py` checks that two of them do not touch each other):
`incus project create mygame -c features.profiles=false -c features.images=false`, then
`EMESH_STATE=$HOME/mygame-state INCUS_PROJECT=mygame VMNET=mygamebr UNDERLAY_NET=10.79.0 RUNTIME=incus PERSIST=1 poc/mesh host init`, and the same
`EMESH_STATE` (and project) on every later `mesh` or `lighthouse-vps.sh` command of that game. Simpler still: run that game from its own clone. Keep `features.networks` off: with it on, Incus only
allows OVN networks in the project and the bridge cannot be created (the client waits for ever). The network is created in the shared set, so give it its own name and subnet.
Then mark both, `touch $HOME/mygame-state/keep` and `incus project set mygame user.emesh-keep=true`: no suite and no `down.sh` deletes a state or the machines of
a project that has its mark, not even started from a shell where the game's variables are still set (`make poc-golden` only checks, and still runs). And keep a copy of the directory somewhere safe (0700: it holds the CA's keys). It happened to our own demo on 2026-12-23: a lab
started from such a shell wiped its state; the game went on, and nobody could be admitted or renewed again.

**Players behind a symmetric NAT: the relay.** A control plane behind your home NAT is reached by hole punching through the lighthouse, which
works when your router keeps the source port. When it does not, or the player's does not either (symmetric NAT on both sides: some carrier NAT,
some corporate routers), they can reach the lighthouse but never each other. Then make the lighthouse a relay as well:
`poc/lighthouse-vps.sh sign <public-host> <lh.pub> --relay`, `poc/lighthouse-vps.sh deploy --ssh "<ssh command>"` and `poc/mesh host refresh cp`
(`--no-relay` undoes it). Every bundle you issue afterwards names the relay; `verify` says `relay on`. The relay reads nothing (Nebula is
end to end encrypted) and your firewall still decides what gets in, but every relayed byte crosses the server twice: about 2.35 bytes of its
traffic per byte (DESIGN.md 15.1), so watch its bandwidth. Proved by `make poc-nat`. Test the game from a network that is not yours before you announce it.

**The lighthouse is a member of the mesh, but not of the cluster.** It gets a `nebula1` address like any host and its outbound rule is `any`, but every
host accepts the Kubernetes API (`tcp/6443`), WireGuard and VXLAN only from the groups `own`, `friends` and `public` (`issue.sh`, since 2026-10-28), and the
lighthouse's certificate has only the group `lighthouse`: whoever takes over the public server reaches the hosts with ICMP and nothing else
(`make poc-page` G10). Running it with `tun: {disabled: true}` as well is a later hardening step (issue #20), noted in [DESIGN.md](DESIGN.md) section 6.
The same server can carry the public page ([PUBLIC-PAGE.md](PUBLIC-PAGE.md)): it holds no credential either.

## What this guide does not cover yet

OIDC logins for persistent participants are not built (the automatic tick, quotas, the idle kick and the optional public request page, [PUBLIC-PAGE.md](PUBLIC-PAGE.md), are built), and the LoadBalancer/BGP on own nodes (issue #13) is a proof of concept only. See the gap table in [POC-STATUS.md](POC-STATUS.md). Join by signed pull request (issue #12) exists as a proof of concept for the maintainer's own game: [participants/README.md](../participants/README.md) (`participants.py sync` takes the same `EMESH_STATE`).
