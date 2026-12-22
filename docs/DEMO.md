---
tipo: runbook
id: k8s-lan-party-demo
version: 0.4.0
fecha_alta: 2026-10-21
fecha_ultimo_cambio: 2026-12-22
categoria: plataforma
dueno_agente: casa-orquestador
pieza: k8s-lan-party
meta: ../meta.yml
depende_de: [docs/DESIGN.md, docs/HOST-YOUR-OWN.md, poc/pool.yaml]
lo_usan: [README.md]
docs: [docs/GOLDEN-RULES.md, docs/POC-STATUS.md, docs/ADMISSION.md]
scripts: [poc/pool.py, poc/pool.yaml, poc/admission.py, poc/poc-admission-auto.sh, poc/issue.sh, poc/revoke.sh]
runbooks: []
tags: [demo, publico, pool, diseno]
---

# The public demo

**Status (2026-12-22): open.** The maintainer gave the go on 2026-11-04 (issue #16). Running on the maintainer's own machines:

- a lighthouse on a small public server, and a persistent control plane at home that is reachable only through it;
- the public page, [play.cybercirujas.club](https://play.cybercirujas.club): it shows the free places, takes requests and hands out sealed bundles
  ([PUBLIC-PAGE.md](PUBLIC-PAGE.md)); the places and how long one lasts are the host's choice, and the page always says the current ones;
- admission with its waiting list, limits per person, the automatic tick and the panic switch ([ADMISSION.md](ADMISSION.md));
- the house's Doom match, on the air at [/live](https://play.cybercirujas.club/live) ([LIVE-PAGE.md](LIVE-PAGE.md)).

It is a demo on one person's hardware: it can be off, and nothing in it is backed up for a visitor. The relay for symmetric NAT
(`lighthouse-vps.sh sign --relay`, `make poc-nat`) is built; whether the demo's lighthouse uses it is the host's choice.

The idea in one picture: a small public server with a few slots that rotate. Anyone can try the mesh for a limited time (one hour by default), with a fixed number of
slots, no persistence, and no way to reach anything of the host's.

```mermaid
flowchart LR
  V["visitor"] -->|"HTTPS: demo page, slot status, request an invite"| E["border / reverse proxy"]
  E --> A["demo app: admission + pool logic (pool.py)"]
  A -->|"signs with the POOL CA (online key, group public only)"| B["bundle, 1 h certificate, join token burned on registration"]
  V -->|"Nebula UDP 4242"| L["lighthouse (public address)"]
  V -.->|"inside the mesh only"| C["control plane (API on its Nebula IP, never public)"]
  A --> R["reaper: at lease end kick, blocklist, free the slot"]
```

## What is public and what never is

| Public | Never public |
| :--- | :--- |
| the demo page (HTTPS), the slot status | the Kubernetes API (reachable only over Nebula) |
| the lighthouse, **UDP 4242** | the persistent CA key (offline); SSH and any management port |
| | anything of the maintainer's home network |

The demo uses the **pool CA** only. Its key sits with the automatic issuer and can mint `public` certificates and nothing else (the CA is
created with `-groups public`, proved in `poc-ca.sh`). If it leaks, you drop the pool CA from the trust bundle and only the pool goes down
(`B10`-`B13`); persistent friends are untouched.

The lighthouse server is public, and it is a member of the mesh (a `nebula1` address, outbound `any`), but not of the cluster: since 2026-10-28 every host accepts
the Kubernetes API, WireGuard and VXLAN only from the groups `own`, `friends` and `public`, so whoever takes the server over reaches the hosts with ICMP only
(`make poc-page` G10). Running it as an introducer only (`tun: {disabled: true}`) is a further hardening step (DESIGN.md section 6, issue #20).

## Configuration (the numbers live in `poc/pool.yaml`)

| Setting | PoC value | Meaning |
| :--- | :--- | :--- |
| `slots` | 2 | at most N participant nodes; a join over capacity goes to a FIFO waiting list |
| (namespaces) | one per place | each player gets `play-<name>`, made at the invite and deleted with the lease |
| `lease_seconds` | 3600 | the 1 h lease; the Nebula certificate has the same expiry |
| `cooldown_seconds` | 3600 | an identity waits this long after its lease |
| `daily_leases_per_identity` | 2 | at most this many leases per identity in any 24 h (rolling window) |
| `identity_ipv4_prefix` / `identity_ipv6_prefix` | 32 / 64 | what counts as one person: an IPv4 address (or its /24) and an IPv6 /64 |
| `rate_window_seconds` / `rate_max_requests` | 600 / 5 | per-identity request rate limit (built) |
| `idle_kick_seconds` | 900 | no node, NotReady or no workload for this long: evicted early (built) |
| `quota_*`, `limit_*` | 10 pods, 1 CPU, 1 GiB, 2 GiB of disk | the ResourceQuota and LimitRange of each player's namespace (built) |
| `trusted_proxies` | the reverse proxy | only this address may set `X-Forwarded-For` |

Also built: ResourceQuota and LimitRange per player namespace (no LoadBalancer, no NodePort), one node per invite, at most one active lease
per source IP. IP limits are weak (carrier NAT hurts honest users, a VPN bypasses them): they stop casual abuse. An optional GitHub-OAuth lane
would limit per account.

The table is the file's default. The running demo's places and lease are on its page.

## The runbook, as it was carried out

Each step is a separate change with its own rollback; the maintainer approved each one. Kept for a host who opens a demo of their own.

**Prerequisite: the go-public checklist (issue #16).**
- [x] `make poc-join`, `poc-ca`, `poc-placement` and the Cilium suite green and identical on two runs
- [x] the README commands verified from a clean clone
- [x] `SECURITY.md` present; branch ruleset ready; git history scanned for secrets
- [x] the pool's cluster side built and tested; the persistent CA key offline; the pool CA online key stored as a protected secret

**1. A small public server for the lighthouse.** A VPS with a stable address, `nebula` 1.11.2, the `lh` bundle, **UDP 4242** open and nothing else except SSH from known addresses.
Rollback: destroy the VPS; no bundle is valid without a lighthouse. **Automated and tested on a VM: `poc/lighthouse-vps.sh` (`make poc-lighthouse`, 23 checks); applied on the maintainer's server 2026-10-27.**

**2. A public name for the lighthouse and the demo page** (a subdomain). *Needs the maintainer's OK: DNS.* Rollback: remove the record. **Done 2026-10-27** (one `A` record, TTL 300).

**3. The demo page behind the border** (HTTPS reverse proxy to the admission app; the app trusts `X-Forwarded-For` only from the proxy's address). *Needs the
maintainer's OK: the home border.* Rollback: remove the route; the page disappears, the mesh keeps working for current leases.

**4. If the control plane stays at home:** a NAT/port-forward is **not** required for the control plane, because nodes reach it over Nebula via the
lighthouse. Only the lighthouse (UDP 4242) is public. If the lighthouse is at home instead of a VPS, forwarding UDP 4242 through NAT is the single
change to the edge and needs the OK. Rollback: remove the forward.

**5. Switch on admission** (`slots: 2`, lease 1 h). By hand: `mesh host request / approve` and a timer running `mesh host reap`. Automatic (B1): a timer
running `mesh host auto --once` every minute (the unit and the cron line are in [HOST-YOUR-OWN.md](HOST-YOUR-OWN.md)), `ADMISSION_NOTIFY_CMD` pointed at the
host's bot, the metrics published, then `mesh host auto on`; with the public page, requests come in and sealed bundles go out by themselves. Watch `mesh host auto status`, `mesh host players` and `emesh_admission_last_tick_timestamp_seconds`. Rollback:
`mesh host panic` (auto off, slots 0, every lease expelled), then stop the timer.

**6. Abuse switch.** `mesh host panic`: auto off, effective slots 0, every active lease expelled, the outbox emptied; idempotent; `mesh host panic --clear`
reopens with auto still off (by hand: `slots: 0` and `mesh host reap --all`). Practise it before announcing (`poc-admission-auto` AA32-AA35 do).

## Limits and honest warnings

- A visitor's machine is `public`: private workloads never land on it, and the visitor can see whatever runs on it (golden rule). Demo workloads must be shareable only.
- A lease is hard: at its end the place is taken back. Nothing persists. No Secrets, no hostPath, no privileged pods on shared nodes (Kyverno, section 5 of DESIGN.md).
- The demo shows the mesh and the placement rule; it is not a compute marketplace.
