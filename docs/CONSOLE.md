# The host console: one local API, the CLI and a web console as its clients

Status: **decided** (RFC of [#85](https://github.com/villadalmine/k8s-lan-party/issues/85), milestone v0.4.0): PR #94 merged on 2026-11-13
and the decision is recorded in #85; released in v0.4.0-poc. **Built so far: #86**, the daemon on the unix socket (role `local`) and every read
(`mesh host console`, `poc/console/server.py`, `poc/console/actions.py`, the unit in `poc/console/deploy/`), and **#87**, the mutations:
plans and confirm tokens, the job queue and panic's own lane, timeouts, the audit log and the `console_action` notify
(`poc/console/mutate.py`), and `panic` writing its switch before it waits for the ledger (`poc/admission.py`), and **#88**, the CLI
as a client: `poc/mesh` sends registry verbs to the daemon (`poc/console/client.py`), takes the engine's lock (`poc/meshlock.py`) and
writes the audit line of what it runs directly. The pieces are [#86](https://github.com/villadalmine/k8s-lan-party/issues/86) (the daemon and its reads),
[#87](https://github.com/villadalmine/k8s-lan-party/issues/87) (mutations, confirmation, jobs, audit),
[#88](https://github.com/villadalmine/k8s-lan-party/issues/88) (the CLI as a client),
[#89](https://github.com/villadalmine/k8s-lan-party/issues/89) (the web console) and
[#90](https://github.com/villadalmine/k8s-lan-party/issues/90) (docs, learn mode, What's new). The draft of the API is
[`poc/console/openapi.json`](../poc/console/openapi.json); `tests/test_console_spec.py` keeps it and the tables below in step.

## Why

Every operator action on the control plane is a `mesh host` verb today: shell in `poc/mesh`, Python in `poc/admission.py` and `poc/party.py`.
That works for one person at a terminal. A web console, and later the chat bot of [#50](https://github.com/villadalmine/k8s-lan-party/issues/50),
need **one door with the same rules, the same authentication and the same audit**, instead of each wrapping the shell its own way.

So: one small local API in front of the engine. The CLI stays, with the same commands and exit codes, and becomes one client of that API;
the web console is the second; the bot will be the third. The API adds no behaviour of its own: it runs the engine, and only from a fixed list.

## What it is, and what it is not

- **One daemon, `poc/console/server.py`, Python standard library only**, like `poc/page/page.py` (no new core dependency, CONTRIBUTING.md). It
  imports page.py's security headers and strict body rules instead of writing them again.
- **It runs the engine, never reimplements it.** Each mutation is `poc/mesh host ...` started as an argument list (no shell), with
  `EMESH_DIRECT=1`, from a fixed **action registry** (`poc/console/actions.py`, mirrored in `x-actions` of `openapi.json`). The CLI stays the
  single source of behaviour: a fix in the engine is a fix for every client.
- **Local only.** A unix socket for the host's own user, and an optional web listener on the **loopback** and nowhere else. The control plane
  shares the Nebula network with strangers (the pool's players), so the server refuses any other address, the Nebula IP included. From another
  machine the way in is an SSH tunnel to the host. It is **never public, and never on the page server** (docs/PUBLIC-PAGE.md): the public page
  stays the only thing on the internet, and it still holds no credential.
- **Not a Kubernetes dashboard.** It shows the game (queue, leases, players, parties, events), not cluster objects, and it holds no kubeconfig
  of its own: only the engine calls `kubectl`, as it does today.
- **Not in the safety path.** The tick timer keeps calling the engine directly, so lease expiry never depends on the daemon; `mesh host
  panic` from the CLI **always** runs the engine directly, never through the API; and through the API `panic` never waits behind another
  job (below, "Jobs, locks and timeouts"). The public page's puller (`poc/page/puller.py`) runs `mesh` directly too (`EMESH_DIRECT=1`,
  #88): public intake never depends on the daemon, nor takes the host's queue slots or rate limit. It starts each `mesh` in a process group
  of its own and kills the whole group at its timeout: killing `mesh` alone would free the engine's lock while the verb it runs in a child
  goes on.
- **One environment.** Once the CLI forwards to the daemon (#88), the engine runs with the daemon's environment (its systemd unit:
  `POOL_CONFIG`, `TOKEN_TTL`, `REVOKE_WAIT`, `ADMISSION_NOTIFY_*`; and what `poc/lib.sh` reads from `$STATE`, such as `LH_RSH` in
  `$STATE/lighthouse.env`), not the operator's shell's: the client sends argv only. A
  variable set in the shell for one command then needs `EMESH_DIRECT=1` on that command; #88 lists the variables in the unit.
- **The CA never moves.** The persistent CA key stays in `.state/ca/`, and no request from the web (role `console`) can make it sign.

![The host console: clients, the API, the engine and the state](diagrams/console.svg)

*Diagram ([source](diagrams/console.mmd)): the CLI talks to the socket, the browser to the loopback through an SSH tunnel; the API runs
registry verbs through the engine and reads the state directly; the timer never goes through the API.*

## Roles and transport

| Role | How a client gets it | Can run | Never |
| :--- | :--- | :--- | :--- |
| `local` | the unix socket `$STATE/console/api.sock` (or `EMESH_CONSOLE_SOCK`), in a 0700 directory, and the peer's uid (`SO_PEERCRED`) equal to the daemon's | the whole registry | what is not in the registry (below) |
| `console` | `127.0.0.1:8090` (or `[::1]`), `Authorization: Bearer <token>` | the registry minus the verbs marked local only | `approve --trust friends`, `invite`, `bundle`, `refresh` (the persistent CA, a private key, a running machine's config); init, down, lighthouse, page server, participants |

The chat bot of #50 will be a `console` client with a token of its own; whether it gets a narrower role is decided there.

**The socket.** A unix socket path has at most 107 bytes. With `EMESH_STATE` deep in a home directory `$STATE/console/api.sock` can be
longer: the daemon then refuses to start (exit 2) and says to set `EMESH_CONSOLE_SOCK` (for example under `$XDG_RUNTIME_DIR`, which is 0700
and the user's own); the CLI reads the same variable.

**The web listener** (built in #89). `mesh host console --web 127.0.0.1:8090`. The address must be a loopback IP literal (`127.0.0.0/8` or
`[::1]`) with a port; `0.0.0.0`, `::`, the Nebula IP, a LAN address and every name (`localhost` included: what a name resolves to can change)
are refused at start (exit 2), before the socket is created. The page is three static files (`poc/console/static/`: `index.html`,
`console.js`, `console.css`), served from memory with page.py's headers and CSP: no build, no framework, no third-party file, no inline
script or style, and everything that came from the server is written with `textContent`. The page itself needs no token (it holds
nothing); every `/api/v1/` call on this listener does. The API is the socket's, with role `console`: `GET /actions` lists only the verbs
that role may run, and the job output it sees is redacted (only the `local` role, on the socket, sees the raw output, the #85 decision).

The bearer token is 32 random bytes (base64url); the daemon keeps only its SHA-256 in `$STATE/console/web.token.sha256` (0600), reads it on
every call and compares with `hmac.compare_digest`. A confirm token issued to the web is bound to the hash of the web token in use (behind
the SSH tunnel every peer is 127.0.0.1, so the address would prove nothing); its audit line says `source: web`, `role: console`, `uid:
null`.

The token's life: `mesh host console url [--web ADDR]` makes a new token (the old one dies at once) and prints it **once**, in a link
`http://127.0.0.1:8090/#t=<token>`. "One-time" means the link: the token itself is a bearer token, valid until the next `url` or
`rotate-token`. It survives a restart of the daemon (only its hash is on disk, and the daemon reads it there), but nothing can print it
again: a lost link needs a new `url`. The fragment never reaches a server log or a `Referer`; the page moves the token into
`sessionStorage` (a reload of the tab keeps working, closing the tab forgets it) and removes it from the address bar. `mesh host console
rotate-token` kills it without a new link. Both commands run on the host only, directly, never through the API, so a stolen token cannot
mint the next one. The token never reaches the engine: not in its argv, not in its environment.

Host and Origin: the `Host` header must be the address the daemon listens on, `127.0.0.1`, `[::1]` or `localhost`, with its port, and an
`Origin`, when the browser sends one, must be `http://` and one of those; anything else is 403, for every method, the page included, so a site that makes
its name resolve to 127.0.0.1 (DNS rebinding) gets nothing. There are no CORS headers (`OPTIONS` is 405), no cookie, and the API reads
JSON bodies only (415 for a form).

Bad tokens: only a **wrong** token counts (a request with no `Authorization` header is a plain 401 and counts nothing, so a page that merely
points at the loopback cannot lock the operator out). 10 wrong tokens in 10 minutes give 429 on the web listener's API for 10 minutes, the
right token too (the page still loads and says so). Anyone on the host can reach a loopback port, so the way out is immediate: a new token
(`mesh host console url` or `rotate-token`, on the host) lifts the lockout and starts a new count. The socket is not affected, so those
commands always work.

### Reaching the consoles: an SSH tunnel, or a local ingress

Both consoles (the host's, `mesh host console --web`, and a player's, `edge-mesh console`) listen on the **loopback only** and accept a
request only when its `Host` (and `Origin`, when a browser sends one) is their own loopback address and port: `127.0.0.1:<port>`,
`localhost:<port>` or `[::1]:<port>`. That is what keeps a malicious web page (DNS rebinding) away. So there are two ways in; publishing a
console to the internet is not one of them yet (#116).

**1. An SSH tunnel (the default).** Nothing new is opened on the host: the tunnel brings the loopback port to your machine. Use the
**same port** on both ends, because the daemon checks the `Host` header against its own port.

```sh
# on the host (or in the systemd unit's ExecStart): the daemon with the web console
./mesh host console --web 127.0.0.1:8090
# on your machine: the tunnel, then a link (the token is in its fragment; open the link in your browser)
ssh -N -L 8090:127.0.0.1:8090 you@your-host &
ssh you@your-host 'cd <the clone>/poc && ./mesh host console url'
```

To keep it, put it in `~/.ssh/config` on your machine, then `ssh -N console-host` (add the player console's port the same way if you run one
on a machine you reach by SSH):

```
Host console-host
    HostName your-host
    User you
    LocalForward 8090 127.0.0.1:8090
    ExitOnForwardFailure yes
    ServerAliveInterval 60
```

The week demo (`poc/doom/week.sh`) writes its tunnel line to `.week/week/tunnel`: the host console on the lab host's loopback, and
petersen's console through a relay on her VM's lab address that accepts the lab host only (Incus proxies into a VM are NAT-only).

**2. A local ingress (a reverse proxy on your own machine or LAN).** To open a console from another device of your home network without
SSH, run a reverse proxy **next to the daemon** that serves TLS on the LAN and forwards to the loopback, rewriting `Host` and `Origin` to the
daemon's own (tested with Caddy 2.11.9: the page loads, the API answers 401 without the token and 200 with it, and a confirmed action goes
through):

```
# Caddyfile on the host: https://console.lan for the LAN, the console on 127.0.0.1:8090
https://console.lan {
	tls internal                                  # or your own certificate; never plain HTTP: the token travels in every request
	@lan remote_ip 192.168.0.0/16 10.0.0.0/8      # your LAN only
	handle @lan {
		reverse_proxy 127.0.0.1:8090 {
			header_up Host 127.0.0.1:8090
			header_up Origin http://127.0.0.1:8090
		}
	}
	respond 403
}
```

What changes when you do it: the console's token becomes the only lock for anyone on that network (keep it in a private file; `mesh host
console url` rotates it); 10 wrong tokens lock the web listener for everyone, so a device on the LAN can lock you out (a new token lifts it,
from the host's shell); the audit lines still say `127.0.0.1`, because the proxy is the peer. Rewriting `Origin` is safe here only because the
page sends its token in a header, never in a cookie: a foreign site without the token gets 401. Do not point a public name or the internet at
it; that is #116.

![The web console: the status of the game and one button per action of the console role](images/console-status.png)

*The status view (made-up data). One button per action the `console` role may run; the red ones show their plan first.*

![The plan of a kick: what it will do, and the player's name typed to confirm](images/console-plan.png)

*Kick shows its plan and asks for the name (panic is one click on purpose); a wrong name costs no new plan.*

## The verbs: what each one does to the state, and how the API treats it

Every `mesh` verb is in this table, also the ones that never go through the API. **Reads** are GETs; **mutations** are
`POST /api/v1/actions/{verb}`; *confirm* is how a mutation is confirmed (below). `mesh party ... --as` and `mesh play` are the local
simulation of a player's machine, not host actions.

| `mesh` verb | Today | Danger | API | Confirm | Roles |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `host admission-status` | read | | `GET /status` (`status --json`, exists) | | local, console |
| `host waitlist` | read | | `GET /requests` (`--json`: #86) | | local, console |
| `host leases` | read | | `GET /leases` (`--json`: #86) | | local, console |
| `host players` | **mutates**: burns the join token of every registered node and rewrites the node guard (`poc/mesh`, `host players`) | | `GET /players` from a pure-read `players --json --read-only` (#86); the burn stays in `burn` and the tick | | local, console |
| `host activity <name>` | read | | `GET /players/{name}/activity` | | local, console |
| `host party list` | **mutates**: reconciles first (`poc/party.py`, `list` runs `reconcile`) | | `GET /parties` from a pure-read `party list --json --read-only` (#86) | | local, console |
| `host admission-metrics` | read | | `GET /metrics` (text) | | local, console |
| (events.jsonl) | read | | `GET /events` | | local, console |
| (audit.jsonl) | read | | `GET /audit` | | local, console |
| `host request <name>` | mutates | low | `request` | none | local, console |
| `host reject <name>` | mutates | low | `reject` | none | local, console |
| `host approve [<name>] --trust public` | mutates, signs with the pool CA | high: a stranger joins | `approve` | click | local, console |
| `host approve ... --trust friends` | mutates, signs with the **persistent CA** | high | `approve` with `trust: friends` (`x-actions`: `arg_roles`) | click | local |
| `host auto --once` | mutates (the tick) | low: what the timer does every minute | `tick` | none | local, console |
| `host auto on` | mutates | high: approvals without a human | `auto-on` | click | local, console |
| `host auto off` | mutates | none: closing is always safe | `auto-off` | none | local, console |
| `host auto status` | read | | in `GET /status` | | local, console |
| `host panic` | mutates | high, but its point is speed | `panic` | click | local, console |
| `host panic --clear` | mutates | high: reopens admission | `panic-clear` | click | local, console |
| `host burn` | mutates | low | `burn` | none | local, console |
| `host reap` | mutates: only leases that ended | low: what the tick does | `reap` | none | local, console |
| `host reap --all` | mutates | high: everyone out now | `reap-all` | type `all` | local, console |
| `host reap --name N` | mutates | high | `reap-one` | type the name | local, console |
| `host kick <name>` | mutates | high | `kick` | type the name | local, console |
| `host revoke <name>` | mutates | high | `revoke` | type the name | local, console |
| `host party reconcile` | mutates | low: what the tick does | `party-reconcile` | none | local, console |
| `host party end <a> <b>` | mutates | medium | `party-end` | click | local, console |
| `host watch status --json --read-only` | read: the host's watcher, its parties with game owners and its spectators (D6 of CONSOLE-MODES.md) | | `GET /watch` | | local, console |
| `host watch frame <owner>` | read: one JPEG of the host's spectator, through the API server to the host's own pod (D7's host path) | | `GET /watch/{owner}/frame` (the daemon's own channel, at most 4 a second) | | local, console |
| `host watch invite <owner>` | mutates: the host's half of a party with a game's owner | medium: the host asks to watch | `watch-invite` | click | local, console |
| `host watch leave <owner>` | mutates: that party closes | none: leaving is always safe | `watch-leave` | none | local, console |
| `host watch start <owner> [--follow <player>]` | mutates: a spectator pod in watch-host, on an own machine; needs the open party | low: only what the owner accepted | `watch-start` | none | local, console |
| `host watch stop <owner>` | mutates: removes that spectator | none | `watch-stop` | none | local, console |
| `host live on` | mutates: the house match may stream to the public page again | low: players in the house are broadcast, as their accept told them | `live-on` | click | local, console |
| `host live off` | mutates: the page says offline and stays so; the match and the demo keep running | none: going off the air is always safe | `live-off` | none | local, console |
| `host bot-profile <robot> <profile>` | mutates: the host's choice of a house robot's brain (#129) and its difficulty (`tactical:easy`, #190); that robot alone starts again with it | low: the robot leaves the match for a few seconds | `bot-profile` | click | local, console |
| `host bots --json --read-only` | read: each house robot's brain, pod, frags and deaths | | `GET /bots` | | local, console |
| `host talk on`, `off`, `status`, `try`, `run` | the robots talk on the game's chat with a model the host names (#201, [ROBOT-BRAINS.md](ROBOT-BRAINS.md)) | medium: what players say to a robot goes to that model | **never**: typed on the host, for it takes an address and a key's file | | |
| `host live status --json` | read: the switch and whether the streamer runs | | `GET /live` | | local, console |
| `host panel --json` | read: the panel, counts and states only, with the host's profile config ([PANEL.md](PANEL.md)) | | `GET /panel` | | local, console |
| `host game start <owner>` | mutates: a Doom server (pod and UDP Service) in the owner's namespace, on the owner's node (#102) | medium: a new workload on a player's machine | `game-start` | click | local, console |
| `host game stop <owner>` | mutates: removes it; everyone in that game is out | high | `game-stop` | type the name | local, console |
| `host watch init`, `host watch down` | create or remove the watcher's namespace (down closes its parties and removes every spectator) | | **never**: typed on the host (`GET /verbs` shows them disabled) | | |
| `host watch [status]` | mutates (reconciles, like `party list`) | | `GET /watch` is its pure read | | |
| `host llm on [<provider>]` | mutates: the gateway to the language models, or one provider of it; from here on it may cost money, up to its budgets ([AI-GATEWAY.md](AI-GATEWAY.md), #42) | medium | `llm-on` | click | local, console |
| `host llm off [<provider>]` | mutates: nobody reaches the models, or that provider | low: it only stops spending | `llm-off` | none | local, console |
| `host llm provider`, `host llm key` | write an address and a paid key's file, or make a client's key and its budget | | **never**: typed on the host (`GET /verbs` shows them disabled) | | |
| `host llm model`, `forget`, `unkey`, `try`, `down` | the rest of the gateway's settings | | **never**: typed on the host | | |
| `host invite <name>` | mutates, signs (persistent CA for `friends`), writes a private key | high | `invite` | none (local only) | local |
| `host bundle <name>` | writes a tarball with the player's key | high | `bundle` | none (local only) | local |
| `host refresh <name>` | rewrites and applies a running machine's Nebula config (`lh`, `cp` too) | high | `refresh` | none (local only) | local |
| `host init` | creates the CA, the lighthouse, the control plane | | **never**: the daemon lives in the state it creates | | |
| `host down` | removes everything, the state too | | **never**: it would delete the daemon's own socket and audit | | |
| `play`, `party ... --as` | local simulation | | **never** | | |
| `host console [--web ADDR]` (new, #86) | runs the daemon | | **never**: it is the daemon | | |
| `host console url`, `host console rotate-token` (new, #89) | write the web token's hash | | **never**: only on the host, direct, so a stolen token cannot mint the next one | | |

Also never through the API: `poc/lighthouse-vps.sh` and `poc/page/page-server.sh` (they hold ssh commands to other servers),
`poc/participants.py sync` (the persistent CA and the signed participant files), `poc/issue.sh`, `poc/up.sh` and `poc/down.sh`.

## The API

REST and JSON under `/api/v1`, described by [`poc/console/openapi.json`](../poc/console/openapi.json) (OpenAPI 3.1). The same routes answer on
the socket and on the loopback; only the role differs.

| Route | What |
| :--- | :--- |
| `GET /api/v1/health` | the daemon answers, its version and the caller's role; calls no engine |
| `GET /api/v1/status` | places used and total, waiting, eligible now, next to end, auto, panic, last tick |
| `GET /api/v1/requests`, `/leases`, `/players`, `/players/{name}/activity`, `/parties` | the lists, from pure reads |
| `GET /api/v1/verbs` | every registry verb, plus `init`, `down`, `watch-init`, `watch-down`, `house-init`, `house-down`, `llm-provider` and `llm-key`, with `allowed` for the caller's role; for the others `why`, and the `command` to type on the host (`invite`, `bundle`, `refresh`, and those eight, which no role runs). A description for a client to draw disabled buttons: the refusal is each POST's (#103) |
| `GET /api/v1/events?since=&limit=`, `GET /api/v1/audit?limit=` | the last lines of each log (at most 500) |
| `GET /api/v1/pool` | capacity and admission switches, active leases and the queue, grouped from existing pure reads; sampled in sequence, so a tick may occur between them |
| `GET /api/v1/page` | the puller's last local observation: `state` (open/closed/unknown), `reported_at`, `age_seconds`, `admission_closed`; no network call or page control |
| `GET /api/v1/metrics` | the admission metrics, Prometheus text, no identities |
| `GET /api/v1/watch`, `GET /api/v1/watch/{owner}/frame` | the host's watcher (D6): its parties and spectators, from a pure read; one JPEG of the host's spectator of that game, through the API server to the host's own pod, at most 4 a second (429 beyond); 404 when none runs. The page draws them as the Watch view (CONSOLE-MODES.md) |
| `GET /api/v1/live` | the live page's switch (`on`/`off`) and whether the streamer runs (`streaming`), from a file and a pid on the host (#119); `live-off` and `live-on` change it. Driving these from a bot: [CONSOLE-BOTS.md](CONSOLE-BOTS.md) |
| `GET /api/v1/panel` | what the proofs of concept are doing now, with the same config the puller uses (`poc/panel.yaml`, or `PANEL_CONFIG` in the daemon's environment), whether it is published or not: [PANEL.md](PANEL.md) |
| `GET /api/v1/bots` | each house robot: its brain (profile, level, where the choice comes from), its pod, the brain the pod runs, frags and deaths (the server's obituaries, and the current session's from its playerlist) (#129) |
| `GET /api/v1/llm` | the house's language models ([AI-GATEWAY.md](AI-GATEWAY.md)): each name and its model, the providers on or off, what each key spent and its limits. Never a key or an address (#42) |
| `GET /api/v1/actions` | the registry entries the caller's role may run: verb, params, confirmation, timeout |
| `POST /api/v1/actions/{verb}` | `{"args": {...}}`: starts a job (202), or answers with a plan to confirm (200) |
| `GET /api/v1/jobs/{id}` | a job: running, done, failed or timeout; the engine's exit code; its output, redacted |

**Strict requests.** page.py's rules: `Content-Length` required (411), at most 4 KB (413), `application/json` only (415), no duplicate keys,
no NaN, no deep nesting. `args` must have exactly the verb's parameters, of the right type; names match `[a-z][a-z0-9-]{1,19}` (the rule of
`admission.py` and `mesh host invite`); free text (`note`, `reason`) is capped and has no control characters. Anything else is 400, and the
engine is not called. The engine then checks everything again, as it does for the CLI.

The **Pool** tab groups capacity, admission switches, leases and the queue; **Players** has the per-player activity check and **Metrics**
shows admission counters. **Public page** shows the puller's last local observation from `page/last-report.json`, written after a successful
report and a read of the page's public status. It includes the observation time and age, and explicitly says it is not live: the page's
operator can close it independently, or it can close itself when reports stop. No file, malformed data or an unsuccessful observation
means **unknown**. A failed report leaves the previous observation with its original timestamp. The console never contacts the page,
reads the puller's ledger or credentials for this view, or offers its open/close switch.

**Reads never write.** A GET reads `admission/state.json`, `auto.json` and the logs itself, or runs an engine read that is pure. Two verbs are
not pure today (`host players` and `host party list`, in the table): #86 adds `--read-only` modes, and a test with a recording fake engine
fails if a GET changes a file or runs a mutating `kubectl`.

**Errors** are `{"error": "<code>", "message": "<sentence>"}`. 401 no or wrong credential, 403 the role may not, 404 not a registry verb,
405 any other method (also `OPTIONS`: there is no CORS), 409 busy or the plan changed, 410 a confirm token wrong, expired or used, 429 rate limit.

## Confirmation: a plan, then a single-use token

A verb whose *confirm* is not `none` runs in two calls:

1. `POST /api/v1/actions/panic` with `{"args": {}}` runs nothing. It answers 200 with a **plan**: what will happen, in sentences, computed
   from pure reads (`panic`: "auto off; slots 0; expel 2 leases: alice (ends 14:05), bob (ends 14:40); empty the outbox"), and a `confirm`
   token: 32 random bytes, valid **60 seconds, once**, bound to the verb, the args, the caller's credential (the socket's uid, or the hash of
   the web token in use: behind the SSH tunnel every web peer is 127.0.0.1, so the address would prove nothing) and a hash of the plan.
2. The same call with `"confirm": "<token>"` (and for `type:*` also `"typed": "<the name>"` or `"typed": "all"`) starts the job. If the state
   changed since the plan (another lease, a lease gone) the plan's hash no longer matches: 409, and a new plan is needed. The typed text is
   checked before the token is spent, so a typo costs no new plan. **`panic` is the exception**: its plan is shown, but it is not compared
   again at the confirm nor when the job starts: whatever the leases are by then, panic expels them all, and it must never be refused for
   being late. A second `panic` while one runs gets that same job (one panic at a time).

A real-browser regression check is available as `poc/console/check-browser.cjs` (optional Playwright on the operator's machine,
never a runtime dependency or a served file). Save the console link in a private 0600 file, tunnel the same free loopback port on both
ends, then run `node poc/console/check-browser.cjs <private-url-file> unknown` (or `open` / `closed` for the expected observation).
`CHROMIUM_PATH` selects an already installed Chromium if needed. The check delays an actual status response without changing its body,
switches tabs immediately, and asserts the selected view stays put and the header leaves loading; it also checks Pool, the dated
Public page observation, Metrics, disabled verbs and fragment removal. The Python stdlib unit suite has no browser DOM: this behavior
is covered by this separate integration check, alongside the lab suite. Never publish the link file.

The web console shows the plan in a dialog: one click for `click` (panic is one click on purpose: it has to be fast), the name typed for
`kick`, `revoke` and `reap-one`, the word `all` for `reap-all`. The CLI (#88) runs both calls itself, so `mesh host kick alice` behaves
exactly as today: the person who typed the command already confirmed it.

## Jobs, locks and timeouts

- A mutation is a **job**: the engine started with `start_new_session` (its own process group), stdout and stderr captured (64 KiB at most),
  an id of 16 hex characters, kept for one hour in memory.
- **One lock, in the engine, for everybody.** Today only part of the engine is locked: admission.py holds a lock on its ledger
  (`state.json`, tested with 12 concurrent writers and 8 concurrent ticks) and the node guard has its own, but `revoke.sh` (the blocklist,
  each machine's `config.yml`) and `party.py reconcile` run unlocked, so a kick from the API could race a tick. #88 adds a file lock that
  `poc/mesh` itself takes (`flock` on `$STATE/mesh.lock`) around every mutating verb, whoever calls it: the timer, the CLI direct, or a job of
  the daemon. The daemon takes no other engine lock (its audit has a short lock of its own, below).
  The lock is taken by the **outermost** `mesh` only. The engine calls `mesh` from inside `mesh` (a `reap`, a tick, `panic` and `approve` run
  `mesh host burn`, `kick` and `invite` through admission.py), and a `flock` is not re-entrant: a nested call that tried to take it again would
  wait for its own parent forever. So the outermost `mesh` takes it, exports `EMESH_LOCK_HELD=<its pid>`, and every nested `mesh` sees the
  marker and runs without locking. The marker alone is not trusted (anyone can set a variable): a `mesh` that sees it checks that the lock
  really is held now (a non-blocking `flock` on `$STATE/mesh.lock` fails), that `$STATE/mesh.lock.owner` (written under the lock) names that
  pid and a holder process that still runs, and that the pid is one of its own ancestors; otherwise it takes the lock as usual. A holder
  removes the owner file before it lets the lock go, and a killed one leaves a file naming a dead holder, so the file left by the last
  holder is never trusted, not even in the moment between the next holder taking the lock and writing its own (a race CI caught). The
  holder must also be the served process itself (admission.py) or its child (lib.sh), so a dead holder's pid reused by another process
  does not pass.
  **Built (#88) with a holder process**, not with a descriptor the whole process tree inherits: any process that outlived the command (an
  ssh ControlPersist master started through `LH_RSH`, a daemonized helper) would have kept such a descriptor, and the lock, for hours.
  `poc/meshlock.py hold` takes the `flock`, prints `locked`, and keeps it while the `mesh` it serves runs (it polls every 0.1 s; a zombie
  counts as gone); it is in the caller's process group, so the daemon's SIGKILL at a timeout frees it too. Python's `fcntl.flock` exists on
  macOS as well, so there is no second mechanism for systems without `flock(1)`. The node guard's own lock stays, nested inside this one.
  `panic` and `live-off` are the verbs `mesh` does not lock (`live-off` touches only a file and the host's own streamer): admission.py takes the same lock itself right after writing the switch
  (`--engine-lock`), so the switch never waits and the expulsions do.
  Whatever runs directly marks its whole process tree direct (`EMESH_DIRECT=1`): a nested `mesh` sent to the daemon would queue behind
  its own parent's lock.
- **Jobs wait their turn, like the CLI does.** The daemon runs one job at a time, in order; while one runs, up to 4 more wait in a queue
  (a fifth gets 409 `busy`). A job that waits behaves like a direct command waiting for the lock, so the CLI through the API keeps the same
  output and exit code (#88: the job keeps stdout and stderr apart, and the client prints each where the engine printed it); the client
  shows `waiting for <verb> (job ...)` on stderr once when the job is still queued after a second. The one difference: the fifth
  caller's 409 makes the CLI exit 75 (`EX_TEMPFAIL`, "busy: 4 jobs waiting, try again"), where a direct command would just have waited.
  A confirmed job's plan is checked again **when the job starts**, not only when it is queued: if the state changed while it waited, the job
  does not run and ends `plan-changed` (exit 75 too); the web console shows the new plan, and the CLI, whose person already confirmed by
  typing the command, asks for a new plan and confirms it itself, at most 3 times, then exits 75.
- **The CLI never runs a command twice, and never hides one that may have run** (#88). Nothing reached the daemon (no socket, a socket
  with nobody behind it): the command runs directly, as without a daemon. The plan's call got no answer: nothing ran, exit 1. A call that
  starts a job got no answer: the job may have run, exit 1, look at the audit before trying again (never a direct run behind it). The job
  started and following it failed: it goes on in the daemon, exit 1, its end will be in the audit. A call that starts a job waits up to
  300 s for its answer (the daemon answers in far less: its plan reads wait 60 s each at most for the ledger's lock, and a job's run time
  is never part of the answer); a GET of a running job, 30 s. **Ctrl-C** stops the CLI, not the job: it says the job goes on (or, when
  it came during the call that starts it, that it may already be queued), then dies by SIGINT, as the direct command would, so a shell
  loop around `mesh` stops too. A direct registry verb stopped with Ctrl-C still leaves its audit line first, then `mesh` dies by SIGINT.
- **`panic` never waits in the daemon's queue**, and its switch does not wait for anybody. Today admission.py writes the ledger and the
  switch only at the end of its locked pass, so a `panic` killed half way would have expelled people and still left panic off, and a `panic`
  started during a long `reap-all` would only close admission when that pass ended. #87 splits it: `panic` first writes the switch (auto
  off, panic on) to `auto.json` with an atomic rename (`write_atomic`), outside the engine's lock; every pass that starts after that sees it,
  and a pass already running does not overwrite it (admission.py writes `auto.json` only when the pass itself changed the switch; it may
  still finish the approvals of the pass it began with the old switch). #87 also makes the commit write only the keys the pass changed, so a
  `panic --clear` that read the switch before a new `panic` cannot put `panic: false` back. The `panic` event is not written there: it goes
  to `events.jsonl` with the expulsions, under the ledger's lock (a line appended outside it could be lost to `flush_events`' rewrite), and
  #87 changes the test that emits it (today only when panic was off at the start of the pass, which a switch written first would make
  false). Then `panic` takes the engine's lock to expel: **that part still waits** for the pass that holds it, as long as that pass lasts
  (900 s at most, a `reap-all`). The switch is immediate; the expulsions are not.
- Each verb has a **timeout** (`timeout_seconds` in the registry, counted from the moment the job starts, not while it waits: 120 s for a
  switch, up to 900 s for `reap-all`). When it passes the process group gets SIGTERM, then SIGKILL 30 s later, and the job ends with exit
  124, like `timeout(1)`. The engine's lock is a `flock` and dies with the process. `panic` has no timeout.
- Rate limit on mutations: 30 a minute per role.

## Audit

Every mutation writes one JSON line to `$STATE/console/audit.jsonl` (0600): time, source (`socket`, `web` or `direct`), role, peer uid,
verb, args (free text cut to 200 characters), whether it was confirmed, exit code, duration, job id. **Through the API or direct**: with #88,
`poc/mesh` writes the line itself for every registry verb it runs directly (source `direct`), and the daemon writes it for its jobs (source
`socket` or `web`). One line per action, not per process: whoever writes the line exports `EMESH_AUDITED=1` (a marker of its own,
because `EMESH_DIRECT=1` is also set by people), and a `mesh` that sees it writes nothing; so the engine the daemon starts, and the nested
`kick` and `burn` inside a `reap`, add no line of their own. One verb is left out by its name, not by who ran it: `auto --once`, the
tick, whose facts are already in `admission/events.jsonl` (a line a minute would drown the rest); a tick run from the console is the
registry verb `tick` and is audited. Every writer appends one line with a single `O_APPEND` write, under `$STATE/console/audit.lock`,
which is also where the file is rotated (1 MiB, one old copy kept), so two writers never interleave or lose a line. The audit has a lock of
its own (#88), held for one write: under the engine's lock, which a command holds as long as it runs (a `reap-all`: up to 900 s), a
daemon job would have waited that long to end. A direct line has `source: direct`, `confirmed: false` (no confirmation step: the command
was the confirmation) and no job id; a call that is not exactly a registry call (`invite --pub FILE`) records its words as `argv`.

A mutation by the `console` role also fires the admission notify hook (`ADMISSION_NOTIFY_CMD`, docs/ADMISSION.md) with the event
`console_action` and a summary (`kick alice: exit 0`), so the host learns about a click from the web on the same channel as the pool's
events.

## Redaction: what never reaches a client

Job output, audit lines, notify summaries and every response pass through one redaction step before they leave the daemon:

| What | Why it could appear | Replaced by |
| :--- | :--- | :--- |
| the value of `LH_RSH` (the ssh command to the external lighthouse) | `poc/revoke.sh` prints it in its warning when the sync fails | `<LH_RSH>` |
| a PEM block (`-----BEGIN ...-----` to `-----END ...-----`) | a key or certificate printed by a tool | `<pem>` |
| a k3s join token (`K10...::...`), a ServiceAccount token (`eyJ...`) | a kubeconfig or an error | `<token>` |
| the page puller's token (the daemon reads the file `$STATE/page/puller.token` at start and redacts its value) | environment, error messages | `<token>` |
| a claim code of the page | puller output | `<code>` |
| the state directory and any home directory | paths in messages | `<state>`, `~` (the same rule as `poc/page/whatsnew/showcase.py`) |

**The local role sees a job's own output (decided in #85 while building #88).** A job's stdout, stderr and output reach a `local` caller
(the unix socket: the host's own uid, which can read `.state` anyway) as the engine printed them, so `mesh host invite alice` through the
API prints the bundle's real path, the same as direct. Everything else stays redacted: every read, a job seen by the `console` role (the
web, #89; the bot, #50), every audit line and every notify summary.

Identities (a visitor's IP) are not redacted: the host sees them in `mesh host waitlist` today, and the console is the host. The notify hook
keeps its own rule (no identity unless `ADMISSION_NOTIFY_IP=1`). #87 has a leak test that plants each of these in a fake engine's output.
The console's own web token is not in this list because it never reaches the engine (above); the daemon keeps only its hash.

## Threats and their tests

In the style of docs/ADMISSION.md ("B2: threats and their tests"): each threat, what stops it, and the test that will fail if it does not.
`C..` are classes of `poc/test_console.py` (`make test`, no network); `K..` steps of the suite `make poc-console` (Incus VMs, #88). The
issue that built each test is in brackets.

| # | Threat | What stops it | Test |
| :--- | :--- | :--- | :--- |
| 1 | a player, a stranger on the Nebula network or someone on the LAN reaches the console | the web listener binds the loopback only and refuses any other address at start; the socket is in a 0700 directory | C01 [#89], K01: a player node cannot connect [#89] |
| 2 | another local user on the host uses the socket | 0700 directory, and the peer's uid (`SO_PEERCRED`) must be the daemon's, else the connection is closed | C02 [#86] |
| 3 | DNS rebinding from the operator's browser (a site that resolves to 127.0.0.1) | `Host` must be `127.0.0.1:<port>`, `[::1]:<port>` or `localhost:<port>`; an `Origin`, when sent, must be the same; else 403 | C03 [#89] |
| 4 | CSRF from another site in the same browser | a bearer header, never a cookie; JSON bodies only (a form cannot send them); no CORS headers, `OPTIONS` 405 | C04 [#89] |
| 5 | the web token guessed, stolen or replayed | 256 bits; only its SHA-256 on disk; compared in constant time; in the link's fragment (no log, no `Referer`), then out of the address bar; `rotate-token` (on the host only); 10 wrong tokens: 429 for 10 minutes, a missing one counts nothing | C05 [#89] |
| 6 | XSS in the console through a player's name, a note, an event or job output | names are `[a-z][a-z0-9-]`, notes have no control characters; the page uses `textContent` only, one script of its own, page.py's CSP (`default-src 'none'`, no inline script, `frame-ancestors 'none'`) | C06 [#89] |
| 7 | command injection through a verb's arguments | the registry has typed parameters; names match the engine's rule; the engine is an argument list, never a shell; hostile values (`;`, `$()`, backticks, newlines, `../`, `--flag`) refused before the engine and checked again by it; a mutation test (the call made with `shell=True`) fails the suite | C07 [#87] |
| 8 | the web reaches the persistent CA or a private key | the role is checked on the server for every call: `console` cannot run `approve --trust friends`, `invite`, `bundle` or `refresh`, nor anything outside the registry | C08 [#87] |
| 9 | an accidental or forced destructive click | two phases: a plan first, then a token bound to verb, args, caller and plan; 60 s, single use; the name typed for kick, revoke and reap | C09 [#87] |
| 10 | a confirm token replayed, or used for something else | single use; bound to verb, args and caller; a different plan is 409 | C10 [#87] |
| 11 | two mutations race (the API, the CLI direct and the timer) | one `flock` taken by `poc/mesh` around every mutating verb, whoever calls it; the daemon runs one job at a time | C11 [#87, #88]: `poc/test_mesh_lock.py` (three writers, never two at once) |
| 12 | a hung engine call holds the lock forever | a timeout per verb from the job's start; SIGTERM then SIGKILL to the process group, exit 124; the `flock` dies with the process | C12 [#87] |
| 12b | panic is slowed or lost: queued behind a long job, or killed half way | `panic` skips the daemon's queue and has no timeout; the CLI's `panic` is always direct; the switch is written first, outside the engine's lock (immediate); the expulsions then wait for the pass holding the lock (honest: up to 900 s behind a `reap-all`) | C12b [#87, #88]: `poc/test_mesh_lock.py` (the switch written while another pass holds the lock; the expulsions after it) |
| 12c | a nested `mesh` deadlocks on the engine's lock | only the outermost `mesh` locks; `EMESH_LOCK_HELD=<pid>` for every nested call, trusted only when that pid holds the lock and is an ancestor; a direct command keeps its nested calls direct | C12c [#88]: `poc/test_mesh_lock.py` (a nested lock, a forged marker, a killed holder, a lingering child), `poc/test_console_cli.py` (a direct tick's nested burn) |
| 13 | a secret leaks through output, audit, notify or a response | the redaction step (above) on every path out; a leak test plants each secret | C13 [#86, #87] |
| 14 | a read changes the game (a token burned, a party reconciled) | pure-read engine modes; a recording fake engine fails the test if a GET writes a file or runs a mutating `kubectl` | C14 [#86] |
| 15 | the daemon is down or busy when it matters | the timer calls the engine directly (expiry never needs the daemon); `mesh host panic` is always direct; the CLI works without the daemon (no socket: direct) | C15 [#88]: `poc/test_console_cli.py` (no socket, a socket with no daemon: direct), K02: the timer expires a lease with the daemon stopped [#88] |
| 16 | denial of service of the daemon | page.py's limits (body size, 16 connections, read timeouts) and a deadline for reading a whole request (20 s: a client that drips a byte at a time is hung up; the work after the request is read, such as a plan's reads, is not under it); 30 mutations a minute; the socket keeps working when the web listener is rate limited | C16 [#86], `a_slow_client_is_hung_up...` [#89] |
| 17 | odd inputs | random bodies, values and paths against every route: no 5xx, the daemon keeps answering | C17 [#86, #87] |
| 18 | another user on the host reaches the web port (a loopback TCP port has no peer uid, unlike the socket) | the token (256 bits) for anything but the page; 10 wrong tokens lock the web API, and `mesh host console url` (on the host, the operator's user) lifts it at once with a new token; the read deadline and the connection limit of row 16 | `a_new_link_lifts_the_lockout` [#89]; what stays open: such a user can keep the web console busy or locked (not the socket, not the CLI) |

**What stays open (honest gaps).** Whoever has the operator's laptop with an open tunnel and the token has the `console` role until the token
is rotated: it can kick, reap and panic, not sign. Anyone who is the host's user can edit `audit.jsonl`: it records, it does not prove. The
console is as safe as the host's SSH; it adds no second factor. The daemon runs as the host's user, the one that can read the CA key in
`.state/ca/`: a bug in the daemon that let a request read a file would expose it. That is why the daemon is small, standard library only,
reads only the files named here, and runs nothing outside the registry; the CA key is not one of the files it reads.

## Decisions (recorded in #85)

| Question | Decided | Why, and what was not chosen |
| :--- | :--- | :--- |
| job output for the `local` role | as the engine printed it; redacted for every other role, the audit and notify (#85, while building #88) | the CLI through the API prints what it prints direct; the socket's peer is the host's user, who reads `.state` anyway |
| a framework (FastAPI, Flask) or the standard library | the standard library, like page.py | no new dependency on the control plane; page.py already has the hardened HTTP parts to import |
| REST/JSON, gRPC or a websocket | REST/JSON with an OpenAPI file; the web console polls (every 5 s, and a job every second while it runs) | readable with `curl`, testable without a client library; a websocket adds a protocol for a page that changes once a minute |
| an existing dashboard (Kubernetes Dashboard, Headlamp, Cockpit) | no | they show cluster objects, not the queue, the leases or the CA verbs, and would need cluster credentials behind a web login |
| where it listens | a unix socket and the loopback; remote only through SSH | the control plane shares the Nebula network with strangers; SSH is already how the host is reached |
| authentication | the socket's peer uid; a bearer token for the web | no password store, no OIDC to run; OIDC can come with #50 if a bot needs it |
| the CLI | stays, as a client (`EMESH_DIRECT=1` keeps the direct path) | the same commands and exit codes; the engine stays the single source of behaviour |
| the timer | stays direct | expiry must never depend on the daemon |

## Player console (#100)

The player console is a separate process and API in `poc/console/player.py`, started on the player's own machine with `edge-mesh console`.
It binds only to a loopback IP (default `127.0.0.1:8091`) and uses a one-time bearer link like the host console. Keep the process and browser
on that machine; the UI is not reachable from the host or another player. Use `edge-mesh console url` to mint a replacement link and
`edge-mesh console rotate-token` to revoke the previous one.

Its only Kubernetes credential is `~/.config/edge-mesh/kubeconfig`, installed by `edge-mesh join` for the invoking user (or `--user` from
a root shell), with owner-only mode 0600. The API sends explicit `kubectl -n play-<name>` requests for that namespace. Kubernetes RBAC is
the authority: the UI's disabled host verbs are only a usability cue, and a handwritten host action receives 403. The console shows the
player's own events, consent ConfigMaps and games whose party status is active. Status shows local Nebula interface state and reachability
of the player's namespace API; it does not read cluster-wide Node objects. The lease countdown decodes the token's expiry for display;
the API server validates the token and decides access. Party invite, accept and leave write only the player's own consent ConfigMaps for
the host's existing reconciliation loop. Data sent to the page is redacted for credentials and node key paths.

**Watching and playing (#101, #102).** Each game card has **Watch** / **Stop watching** (`watch-start`, `watch-stop`: a spectator pod,
`doom-watch-<owner>`) and **Play** / **Leave the game** (`play-start`, `play-stop`: the player's own game client, `doom-play-<owner>`).
Both are pods in the player's namespace, private, so admission pins them to the player's own node; both take the local Doom image (built
with `poc/doom/build.sh` and imported into k3s on that node) and need an active party with the game's owner, or the player's own server for
Play. They count against the player's quota (a spectator 300m CPU and 256Mi, a game client 400m and 384Mi, out of 1000m). A pod left behind
when a party ends keeps its card, marked inactive, until it is stopped. **My agent (#211, #227)** shows the talk with the agent that plays for this person (`edge-mesh agent talk`, [AGENTS.md](AGENTS.md#in-a-friends-game)), leaves it a
line, and when `pod/doom-agent` is running on this player's own node, shows its live PNG stream and lets the player take or return the pod's control lease and drive it directly from the tab (even when an external MCP client commands `doom-agent`). The talk is in files of the person's own home; the model's key stays with the agent and never reaches the console. The routes, all behind the console's token:

| route | what |
| :--- | :--- |
| `GET /api/v1/agent`, `POST /api/v1/agent` | the last lines of the talk, whether a local agent runs, and (when `doom-agent` runs on this node) `pod: true` and `controller` (`agent` or `human`); `{"text": ...}`, up to 500 characters, for the agent |
| `GET /api/v1/agent/picture/{name}` | a picture the talk names |
| `GET /api/v1/agent/frame` | live PNG frame from `pod/doom-agent` on this player's own node (404 when no own-node `doom-agent` runs) |
| `POST /api/v1/agent/lease` | `{"controller": "human" \| "agent"}`: flips `/tmp/lease.json` inside `pod/doom-agent`, opens/closes the key stream, and notifies a local `seat_agent.py` |
| `POST /api/v1/agent/keys` | `{"hold": [...]}` (up to 8 `seat.py` key names): forwards held keys to `pod/doom-agent` while `controller` is `human` (409 otherwise) |
| `GET /api/v1/watch/{owner}/frame` | the spectator's latest JPEG |
| `GET /api/v1/play/{owner}/frame` | the game client's latest JPEG (the page asks 10 times a second, less while it is not ready) |
| `POST /api/v1/play/{owner}/input` | `{"down": [...], "up": [...]}`, at most 8 each, only the game's keys: arrows, Control, space, Alt, Shift, 1-7, comma, period |

The console reaches each pod only by its Pod IP from the player's own node, with that pod's own secret (D7), and keeps the address and
secret 3 seconds. The pod checks the secret and the keys again and sends them to its own virtual display only (`docs/CONSOLE-MODES.md`).

`make poc-player` exercises loopback binding, namespace limits, token display, party consent validation, host-action rejection, and safe
credential installation. It uses the test fake Kubernetes CLI and requires no cluster.

## Relations

- [CONSOLE-MODES.md](CONSOLE-MODES.md) (#99): the decided RFC of v0.6.0 that extends this console to a player mode and to watching and
  playing the game.
- [#50](https://github.com/villadalmine/k8s-lan-party/issues/50): the chat bot becomes the third client of this API, as a `console` client
  with its own token.
- [#48](https://github.com/villadalmine/k8s-lan-party/issues/48): its operator view (the queue, the leases, the events) is this console; its
  public numbers stay on the public page.
- [#41](https://github.com/villadalmine/k8s-lan-party/issues/41): the API is the seam a future operator or CRD model would sit behind. The CA
  never moves.
