---
tipo: runbook
id: k8s-lan-party-renew
version: 1.0.0
fecha_alta: 2026-12-08
fecha_ultimo_cambio: 2026-12-08
categoria: plataforma
dueno_agente: casa-orquestador
pieza: k8s-lan-party
meta: meta.yml
operacion: mantenimiento
requires_maintainer_ok: no
riesgo: "A renewal replaces a machine's mesh certificate. Done wrong, that machine leaves the mesh (NotReady) until its old certificate is put back. Nothing secret moves: a certificate is public and the key never leaves the machine."
desde_donde: "the host's machine, where the game's state (EMESH_STATE) and mesh live"
depende_de: [poc/mesh, poc/renew.py, poc/edge-mesh]
docs: [docs/HOST-YOUR-OWN.md, docs/JOIN.md, docs/DECISIONS.md]
tags: [nebula, certificados, renovacion]
---

# Renew mesh certificates before they expire (#161)

**Why.** Every machine of the mesh has a certificate with an end. When it ends, the machine leaves the mesh: its Kubernetes node
goes NotReady and its pods stop. On 2026-12-05 that took the week demo and the live page off the air with no warning, and the only
way back was to rebuild every VM. Since v0.11 the host sees it coming and renews in place.

## 1. See what expires

```bash
./mesh host expiries          # KIND NAME ENDS LEFT, soonest first: the CAs, every node (lh and cp included), every lease
```

The admission tick also writes an `expiring` event a day before a certificate's end (once per end); the panel shows
`soonest_expiry_hours`.

## 2. Back up (before you renew)

```bash
tar czf mesh-certs-$(date +%F).tgz -C "$EMESH_STATE" bundles ca/ca.crt ca-pool/ca.crt blocklist
```

`mesh host renew` also keeps each replaced certificate next to the new one: `bundles/<name>/host.crt.<old end>`; on the machine,
`edge-mesh renew` keeps `/etc/nebula/host.crt.prev`.

## 3. Renew

| What | Command | Where it is installed |
| :- | :- | :- |
| A machine you reach yourself: your own, the lighthouse, the control plane | `./mesh host renew <name> --for 168h --push` | now, by the host; Nebula reloaded and checked there |
| A friend's machine (persistent CA) | `./mesh host renew <name> --for 168h` | the friend runs `sudo edge-mesh renew` (it reads the ConfigMap `mesh-cert` in their namespace) |
| A lighthouse on a separate server (lighthouse-vps.sh) | `./mesh host renew lh --for 168h` | copy `bundles/lh/host.crt` to the server's `/etc/nebula/host.crt` and reload Nebula there (`kill -HUP`) |
| The week demo | `poc/doom/week.sh renew [days, 30 by default]` | lh, cp and hostpc, in place: what the live page needs |
| A pool place | not renewed | its certificate ends with its lease |

A renewal signs the machine's **same public key** with the CA that issued it, with the same name, address and groups. `--for` counts
from now, and a renewal never shortens a certificate: ask for more than what is left (`mesh host expiries`), or it is refused and
nothing changes. `week.sh renew` asks for 30 days by default. A
certificate may not outlive its CA: `mesh host expiries` shows the CAs' ends (a year); renewing a CA is #43.

## 4. Verify

- The command says `renewed <name>: <old end> -> <new end>` and, with `--push` or on the friend's machine,
  `renew: Nebula took the new certificate and reaches the lighthouse`.
- `./mesh host expiries`: the new end; `kubectl get nodes`: the machine stays Ready.

## 5. Roll back

On the machine, `edge-mesh renew` puts the old certificate back by itself when Nebula refuses the new one or the lighthouse is not
reached. By hand: copy `/etc/nebula/host.crt.prev` over `/etc/nebula/host.crt` and `kill -HUP` Nebula; on the host, copy
`bundles/<name>/host.crt.<old end>` over `bundles/<name>/host.crt`.

Never install a certificate your host did not give you: Nebula does not check its own certificate against its CA when it reloads,
so a foreign one cuts the machine off until the old one is back.

## 6. If you revoke afterwards

`mesh host revoke <name>` blocks every certificate that machine held: the current one and each one a renewal replaced.
