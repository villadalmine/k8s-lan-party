---
tipo: runbook
id: k8s-lan-party-join
version: 0.4.0
fecha_alta: 2026-10-21
fecha_ultimo_cambio: 2026-11-04
categoria: plataforma
dueno_agente: casa-orquestador
pieza: k8s-lan-party
meta: ../meta.yml
depende_de: [docs/REQUIREMENTS.md, docs/HOST-YOUR-OWN.md, poc/edge-mesh]
lo_usan: [README.md, docs/DEMO.md]
docs: [docs/TROUBLESHOOTING.md, docs/GOLDEN-RULES.md]
scripts: [poc/edge-mesh, poc/lib.sh, poc/vm/lib-vm.sh]
runbooks: []
tags: [join, participante, bundle]
---

# Join a game

You received a **bundle** from a host. One bundle, one command.

**A regular of the maintainer's game** (trust `friends`, not the 1 h pool) asks for the bundle by a signed pull request instead: [participants/README.md](../participants/README.md). The bundle then arrives encrypted (`<login>.age`), holds no private key (you made yours) and is opened with `participants.py open`; the join below is the same. Read the golden rule first, because the command makes you accept it:

> What runs on someone else's machine can be seen by its owner. Nothing encrypts a pod from the owner of the node it runs on. Keep
> private things on your own machine. ([GOLDEN-RULES.md](GOLDEN-RULES.md))

**Join flow tested literally, 2026-10-21:** a fresh Ubuntu 24.04 VM (Incus, kernel 6.8, nothing from the PoC scripts installed) joined a control plane
with only the commands below, showed `joined: ... (trust=friends)`, reached the lighthouse and the control plane over Nebula and appeared Ready on the host; an
expired bundle was refused with a clear message. Privileged Docker on WSL2 was run earlier with the PoC's own flow. **Native WSL2** joined on 2026-10-28 with
these same commands (section "In WSL2"). **Not tested:** macOS, bare metal. Which host kind passes which step: [REQUIREMENTS.md](REQUIREMENTS.md), "Host kind against step". **Again on AWS** ([DEMO-AWS.md](DEMO-AWS.md)): an amd64 and an arm64 VM, another network, nothing open inbound, installed the tools below and joined, Ready in about 30 s.

**What you will have at the end:** your machine is a node of the host's cluster, on an encrypted private network; only workloads that their owners marked
shareable (and that opted in to your trust level) can land on it. **Time and cost:** about 10 minutes (downloads included), free.

## What you need

- A **privileged Linux**: a VM, privileged Docker, or WSL2 (see [REQUIREMENTS.md](REQUIREMENTS.md); 2 vCPU, 3 GiB RAM, 12 GiB disk).
- **Outbound UDP 4242** to the host's lighthouse. Nothing needs to be opened inbound on your side (Nebula punches holes).
- The bundle directory: `ca.crt host.crt host.key config.yml join.env kubeconfig`. It holds **your private key** and your access to the cluster; keep it private.
- On the machine, as root (versions pinned in `poc/stack.env`); these are the exact commands that were run:

```bash
sudo -i                                                                              # everything below runs as root
apt-get update && apt-get install -y curl ca-certificates iproute2 iputils-ping git
ARCH=$(dpkg --print-architecture)                                                    # amd64 or arm64 (an arm64 VM, a Raspberry Pi)
K3S_BIN=k3s; [ "$ARCH" = amd64 ] || K3S_BIN=k3s-$ARCH                                # k3s names its arm64 binary k3s-arm64
mkdir -p /opt/nebula && curl -fsSL "https://github.com/slackhq/nebula/releases/download/v1.11.2/nebula-linux-$ARCH.tar.gz" | tar xz -C /opt/nebula
curl -fsSLo /usr/local/bin/k3s "https://github.com/k3s-io/k3s/releases/download/v1.37.1%2Bk3s1/$K3S_BIN" && chmod +x /usr/local/bin/k3s
git clone -q https://github.com/villadalmine/k8s-lan-party.git                      # only for the join script, poc/edge-mesh
install -m 755 k8s-lan-party/poc/edge-mesh /usr/local/bin/edge-mesh
install -d -m 755 /usr/local/lib/edge-mesh/poc/console /usr/local/lib/edge-mesh/poc/page /usr/local/lib/edge-mesh/poc/doom
cp -a k8s-lan-party/poc/console/. /usr/local/lib/edge-mesh/poc/console/ # includes the player console and its static page
install -m 644 k8s-lan-party/poc/page/page.py k8s-lan-party/poc/page/seal.py k8s-lan-party/poc/page/news.py k8s-lan-party/poc/page/live.py k8s-lan-party/poc/page/panelspec.py k8s-lan-party/poc/page/drive.py /usr/local/lib/edge-mesh/poc/page/
(cd k8s-lan-party/poc && install -m 644 admission.py expiries.py pool.py meshlock.py participant.py party.py watcher.py seat_mcp.py seat_agent.py seat_talk.py seat_web.py /usr/local/lib/edge-mesh/poc/)
install -m 755 k8s-lan-party/poc/doom/pod.sh /usr/local/lib/edge-mesh/poc/doom/      # the console's Watch and Play render their pods with it
/opt/nebula/nebula -version && k3s --version | head -1                               # 1.11.2 and v1.37.1+k3s1
exit                                                                                 # return to the player account before joining
```

- A correct clock (NTP). A clock a second behind makes your new certificate "not yet valid".

## Join

```bash
sudo edge-mesh join /path/to/bundle --accept-golden-rule    # from the player account: SUDO_USER installs the user kubeconfig
# Or, from a root shell: edge-mesh join /path/to/bundle --accept-golden-rule --user <player-login>
```

What it does, in order: shows the golden rule and refuses without `--accept-golden-rule`; checks `/dev/net/tun`; copies the files to
`/etc/nebula`; starts Nebula and waits (30 s) for the lighthouse; starts the k3s agent with `--node-ip <your Nebula IP>`, using the join
token over the Nebula tunnel (the k3s token travels over TLS with the CA pinned). Output: `joined: <name> (trust=<level>)`. Run the join
with `sudo edge-mesh join ...` from the player account so `SUDO_USER` identifies the owner of the UI. From a root shell, pass
`--user NAME` explicitly. The join copies the player's namespace kubeconfig to that user's `~/.config/edge-mesh/kubeconfig` (0600). The root-only
node files remain in `/etc/nebula` and `/etc/edge-mesh`. The player starts the UI as their own user with `edge-mesh console` and opens
its one-time loopback link. It also keeps the legacy root-owned
`/etc/edge-mesh/kubeconfig` for `sudo edge-mesh kubectl`. The join prints `your namespace: play-<name>`.

**Your GPU.** If the machine has an NVIDIA card and `nvidia-smi` works, the join declares it as labels on your own node: the model, its memory and how many.
Nothing else about the machine is added. The host reads it; the public page may show only how many machines have one. It gives nobody the use of your card.
After changing the card: `sudo edge-mesh hardware`.

Exit codes you can meet:

| Code | Meaning | Fix |
| :--- | :--- | :--- |
| 2 | wrong usage or no bundle directory | `edge-mesh join <bundle-dir> --accept-golden-rule` |
| 3 | golden rule not accepted | add `--accept-golden-rule` after reading it |
| 4 | no `/dev/net/tun` | use a VM, `docker run --privileged`, or WSL2 |
| 5 | cannot reach the lighthouse | UDP 4242 to the host must be allowed (the host's relay does not help here: it is reached over the same port) |
| 6 | not running as root | run it with `sudo` |
| 7 | the control plane rejected the token, or the node did not register in 90 s | the token works until a node registered with it (the host then burns it) or 8 minutes pass: ask the host for a new invite (under a new name). "The kubelet did not start on this machine" with its last error means this machine cannot run the node (see WSL2 below) |

### In a VM [dell]

The PoC does this for each player (`poc/vm/lib-vm.sh`): create the VM, install `tcpdump wireguard-tools iproute2 iputils-ping curl`, copy
`nebula`, `k3s`, `edge-mesh`, set the clock, put the bundle in `/bundle`, then `edge-mesh join /bundle --accept-golden-rule`.
That automated VM has no interactive player account, so it exercises the legacy root kubeconfig. For a player console in a real VM, join
from that user's account with `sudo edge-mesh join ...`, or pass `--user <player-login>` when running from a root shell.

### In Docker [docker]

A privileged container with the k3s image, `/dev/net/tun` available, and the three files mounted (`poc/lib.sh`, function `new_container`).
For a quick local try use the host's own simulation instead: `./mesh play <name>` from `poc/` ([HOST-YOUR-OWN.md](HOST-YOUR-OWN.md) section 2).
With Cilium, `/sys/fs/bpf` must be a shared mount inside the container (`mount -t bpf bpf /sys/fs/bpf; mount --make-rshared /`);
see TROUBLESHOOTING.md.

### In WSL2 [wsl]

**Tested 2026-10-28** (WSL2 kernel 6.18, a fresh Ubuntu 24.04 distro on Windows 11): `joined`, node Ready about 4 s later, a pod ran on it
and `kubectl exec` reached it; the WSL2 machine sat behind the Windows NAT and the control plane behind a symmetric NAT, so the tunnel went
through the host's relay. Two things to know first:

- **Use a distro without Docker Desktop's WSL integration.** Docker Desktop mounts its resources folder into the distros it integrates with,
  and that mount line has a space the kubelet cannot parse; there the join ends with exit 7 ("the kubelet did not start on this machine ...
  wrong number of fields (expected 6, got 7)"). A distro of its own takes two commands in PowerShell:

```powershell
curl.exe -LO https://cloud-images.ubuntu.com/wsl/releases/24.04/current/ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz   # check it against SHA256SUMS there
wsl --import k8s-lan-party $HOME\wsl\k8s-lan-party .\ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz --version 2
```

- **Every WSL2 distro (and Docker Desktop) shares one network namespace.** The iptables chains the node adds are seen by all of them and
  stay after you leave. Clean them when you are done (below).

Then, in that distro as root (`wsl -d k8s-lan-party -u root`), run the commands of "What you need" (the image already has `curl`).
The 2026-10-28 WSL2 validation tested node registration and the root-owned kubeconfig only; it did not test this user-account handoff.
For player mode, create a local account before joining, pass its name to `--user`, then start the console as that account:

```bash
adduser <player-login>
edge-mesh join /path/to/bundle --accept-golden-rule --user <player-login>   # [wsl]
su - <player-login>
edge-mesh console
```

Leaving, in the same distro: stop the agent and Nebula (`pgrep -a 'k3s|nebula'`, then `kill <pid>`, the `sh -c while ...` supervisor first), and
remove the chains: `iptables-save | grep -iv -e KUBE- -e CNI- -e flannel | iptables-restore` (the same with `ip6tables-save` /
`ip6tables-restore`; the fresh image has no iptables: run them from a distro that has it, the namespace is the same). Then
`wsl --unregister k8s-lan-party` removes the rest.

## Verify (from your machine)

```bash
ip addr show nebula1                  # your Nebula IP (10.77.0.x)
ping -c2 10.77.0.1                    # the lighthouse
ping -c2 10.77.0.2                    # the control plane
tail -n5 /var/log/nebula.log /var/log/k3s-agent.log
```

## Verify (the host sees you)

```bash
./mesh host players                   # your node, READY=True, certificate expiry
kubectl get nodes -o wide             # InternalIP is your Nebula IP
kubectl get node <you> --show-labels  # node-restriction.kubernetes.io/trust=friends|public, set by the host
```

If the host runs trust-based placement, your node has the taint `trust=<level>:NoSchedule`: only **shareable** workloads whose owner opted in
to your level land on it. A private pod aimed at your node is refused at admission.

## Use the cluster: your namespace [dell]

Your bundle carries a kubeconfig of your own, apart from the node's credential: a token for **your namespace `play-<name>` only**, valid until your
lease (or your invite's `--ttl`) ends, and usable only over Nebula (the API listens on the control plane's Nebula address). `edge-mesh kubectl` runs
`kubectl` (or `k3s kubectl`) with it and turns the errors you can meet into one clear line and an exit code:

```bash
sudo edge-mesh kubectl auth whoami                  # system:serviceaccount:play-<name>:user
sudo edge-mesh kubectl get pods                     # your namespace is the default
sudo edge-mesh kubectl apply -f my-pod.yaml         # pods, deployments, ClusterIP services, configmaps
sudo edge-mesh kubectl describe quota               # what you may still use
```

What you may do: pods (with logs and exec), deployments, ClusterIP services and configmaps in `play-<name>`, and read its events, quota and
limits. What you may not: secrets (none at all), nodes, other namespaces, RBAC, tokens, NodePort or LoadBalancer services, `externalIPs`, choosing
a node (`nodeName`) or tolerating the control plane's taint. **Your pods are private unless you label them** `edge-mesh/sensitivity=shareable`:
a private pod runs on your own node only (it is pinned there; aimed at another node it is refused). A shareable pod may run on any player's node,
whose owner can see it (golden rule 1). Your pods reach each other and the cluster DNS, nothing else, and no other player's pod reaches yours
(a NetworkPolicy), unless you and that player both agree to a party (below). Pods must pass Pod Security **restricted** (non-root, no privilege escalation,
`capabilities: {drop: [ALL]}`, `seccompProfile: RuntimeDefault`); a container without limits gets the namespace's defaults. Another kubeconfig:
`KUBECONFIG=/path edge-mesh kubectl ...`.

| Code | Row of the error matrix (DESIGN.md 14.1) | What you see | Fix |
| :--- | :--- | :--- | :--- |
| 10 | 6, Nebula is down | `edge-mesh: Nebula is down (nebula1 has no address), so the cluster cannot be reached` | `sudo edge-mesh start`: see [After a reboot](#after-a-reboot) |
| 11 | 7, another CA (a wrong bundle, or a man in the middle) | kubectl's `x509: ...` and `edge-mesh: the API's certificate is not the one your bundle pins (x509)` | download your bundle again |
| 12 | 8, the token ended (401) | `edge-mesh: 401 Unauthorized: your access ended with your lease (or the host ended it)` | ask for a new place |
| 13 | 9, outside your namespace (403) | kubectl's `... cannot <verb> resource ...` and `edge-mesh: forbidden (403): you may only work in your namespace play-<name>` | use your namespace |
| 14 | 11, the quota | kubectl's `exceeded quota: pool, ...` and `edge-mesh: exceeded quota in play-<name>` | lower the requests or delete something |
| other | a policy (Pod Security, the participant guard) or anything else | kubectl's own message and exit code | read the message: it names the rule |

All six were triggered for real by `make poc-pool` (PL10-PL16, PL21, PL23) on Incus VMs; `poc/test_edge_mesh.py` checks the mapping with a stub.

## Play with a friend: a party [dell]

To reach a friend's namespace (a game server in one, clients in the other) **both** of you agree; nobody else gets in (DESIGN.md 14.2):

```bash
sudo edge-mesh party invite bob                     # alice: "party with bob: your consent is recorded"
sudo edge-mesh party accept alice                   # bob: the host's next tick (about a minute) opens it
sudo edge-mesh party list                           # PEER, PORTS, NICK (the house's), STATUS: active: ports 10666/UDP | waiting for bob to accept | refused: ... | off: ...
sudo edge-mesh party leave                          # either of you: the party closes at the next tick; to play again both agree again
```

Your pods then reach the friend's pods (by Service name, `srv.play-bob.svc.cluster.local`) and theirs reach yours, **only on the game's ports**
(the host's list, `party_ports` in pool.yaml; `--ports 10666/UDP` names fewer, and both of you must share one). Everything else stays as above:
no access to the friend's namespace with kubectl, your private pods still run only on your node, and a third player reaches neither of you. The
party also ends when either of you is kicked or a lease ends, when the host ends it (`mesh host party end alice bob`), or when the host turns
parties off. The consent is a ConfigMap `party-<friend>` in your namespace: it counts against your quota of ConfigMaps. Proved by `make poc-party`.

**A game can be watched** ([CONSOLE-MODES.md](CONSOLE-MODES.md), D2, D3 and D6). A spectator is one more client of the game server, so the rule is the
party's: whoever you accepted a party with can watch the games you host, and nobody else. That includes the host, who has no special way in: the
host asks as `watch-host` (`mesh host watch invite <you>`) and watches only after you run `sudo edge-mesh party accept watch-host`; `sudo edge-mesh
party leave watch-host` ends it. The game server announces every spectator by the name its client gives (the Doom example logs `watch-<name> has
connected`), so nobody is watched without a line saying that someone came in. The name is the client's choice: any party peer running its own
client could call itself `watch-host`. Who *can* watch is your list of parties (`sudo edge-mesh party list`), not the name in the log. A view shows what the game sends about a player, never a screen, a desktop or keys.

### A game to play: Doom (an example, [DESIGN.md 14.3](DESIGN.md))

`poc/doom/` has a Doom server and an automated player for exactly this: [Odamex](https://odamex.net) (GPL-2.0-or-later) with
[FreeDM](https://freedoom.github.io) (the deathmatch game of the Freedoom project, BSD-3-Clause), on `10666/UDP`, the port a party opens by default. The
host builds the image once (`poc/doom/build.sh`; versions and checksums pinned in `poc/doom/doom.env`) and gives you the tarball it prints (`emesh-doom-<version>-<hash>.tar`); you put it into your own node with `sudo k3s ctr -n k8s.io images import doom.tar` (the suite does it for each player: `poc-doom.sh` DM05), so the pods never pull it (`imagePullPolicy: Never`).
One of you runs the server, the others join as clients, and **nobody reaches it until the host's owner and each friend agreed** (below, `romero`
runs the server, `carmack` and `petersen` play):

```bash
# romero: a server in your namespace (Pod Security "restricted": the pod runs as 65534 and never pulls the image; $IMAGE is the name build.sh printed)
poc/doom/pod.sh server "$IMAGE" | sudo edge-mesh kubectl apply -f -
sudo edge-mesh kubectl expose pod doom-server --name doom --port 10666 --protocol UDP
sudo edge-mesh party invite carmack       # and carmack: sudo edge-mesh party accept romero  (the next tick opens 10666/UDP)
sudo edge-mesh party invite petersen      # a second pair; carmack and petersen still do not reach each other
# carmack (and petersen): a robot pod (idle), then it plays through the party and quits
poc/doom/pod.sh client "$IMAGE" | sudo edge-mesh kubectl apply -f -
sudo edge-mesh kubectl exec doom-client -- client.sh doom.play-romero.svc.cluster.local 10666 40 carmack
# romero: his server's log says who connected, joined and left, and when, with frags and deaths
sudo edge-mesh kubectl exec doom-server -- grep -E 'connected|joined|disconnected' /tmp/server.log
```

Before the party (or after `edge-mesh party leave`) the robot prints `no server answered` and the log has no line for it: that is the party working,
not a failure. It is a deathmatch: romero's own robot (`poc/doom/pod.sh client "$IMAGE" doom-bot`, in his namespace) plays too. The whole run is `poc/poc-doom.sh` (DM01-DM52, with the spectators of carmack and of the host, petersen playing from her browser's path, the house match on the live page, the live page on its own with its switch in the console's API, and the panel of what runs under the game); `make poc-doom` does it on Incus VMs.

**Playing from your browser (#102).** `edge-mesh console` (on your machine, as yourself) shows each game you have an active party with:
type the image tag `poc/doom/build.sh` printed, press **Play**, click the picture and play (arrows, Control fires, space opens, 1-7 weapons, 8 and 9 greet the house's robots;
no mouse, no sound). Play runs your own game client as a pod on your machine, inside your quota (400m CPU and 384Mi of your 1000m):
**Leave the game** stops it. Your keys go only to that pod's own screen, never through the host. The console listens on your machine's loopback; to open it from another device of yours, use an SSH tunnel or a local ingress (`docs/CONSOLE.md`, "Reaching the consoles").

**Your AI agent plays for you (#211).** `edge-mesh agent start <player> --image <tag>` puts a player of yours in that game with a seat for an agent, and
`claude mcp add doom -- edge-mesh agent mcp` gives the seat to Claude Code: [AGENTS.md](AGENTS.md#in-a-friends-game).

## After a reboot

Nothing starts the mesh by itself unless you ask for it. After a reboot, run:

```bash
sudo edge-mesh start              # Nebula and the k3s agent again, with what the join left on this machine; it needs no new invite
sudo edge-mesh start --at-boot    # the same, and from now on by itself at every boot (systemd); end it with: sudo systemctl disable edge-mesh
```

`edge-mesh join ... --at-boot` asks for it from the first day. A renewed certificate stays: no file of the bundle is copied. A machine that joined before v0.21
names its bundle once: `sudo edge-mesh start /path/to/bundle`. If your lease has ended it says so (exit 5): ask the host for a new place.
The boot runs a copy of the script that belongs to root (`/usr/local/libexec/edge-mesh`); after you update edge-mesh, `sudo edge-mesh start --at-boot` updates it too.

## When the host renews your certificate

Your machine's mesh certificate has an end (the host told you when; a friend's invite lasts 2 h by default). Before it, the host can
renew it with the same key: then run, on your machine,

```bash
sudo edge-mesh renew        # fetches the renewal from your namespace, installs it, reloads Nebula; the old one comes back if anything fails
```

Your key never moves and nothing else changes. A pool place is not renewed: it ends with its lease. Install only what your host gave
you: Nebula does not check your own certificate against its CA when it reloads.

## Leaving

Ask the host to `kick` you (your token stops working, they blocklist your certificate, remove the node and delete `play-<name>` with
everything in it: keep nothing there you need). The end of a pool lease does the same. To clean your own machine afterwards, stop Nebula and k3s and
delete `/etc/nebula` and `/var/lib/rancher` **[not tested as a script]**; in a VM or container, delete the machine; in WSL2 see "In WSL2" above.

If your bundle expires, your tunnel closes by itself (Nebula `disconnect_invalid`); ask for a new bundle.

## Problems

[TROUBLESHOOTING.md](TROUBLESHOOTING.md) lists every problem the PoC hit, with the command that diagnoses it.
