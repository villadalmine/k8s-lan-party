---
tipo: runbook
id: k8s-lan-party-public-page
version: 0.3.0
fecha_alta: 2026-10-28
fecha_ultimo_cambio: 2026-11-04
categoria: plataforma
dueno_agente: casa-orquestador
pieza: k8s-lan-party
meta: ../meta.yml
estado: construida y probada (make test; make poc-page en VMs Incus y con un servidor y un visitante en la nube); opcional
depende_de: [docs/ADMISSION.md, docs/HOST-YOUR-OWN.md, poc/page/page.py, poc/page/puller.py, poc/page/seal.py, poc/page/visit.py, poc/page/page-server.sh, poc/lighthouse-vps.sh]
lo_usan: [README.md, docs/HOST-YOUR-OWN.md, docs/ADMISSION.md, docs/JOIN.md]
docs: [docs/ADMISSION.md, docs/HOST-YOUR-OWN.md, docs/DESIGN.md]
scripts: [poc/page/page.py, poc/page/news.py, poc/page/whatsnew/showcase.py, poc/test_whatsnew.py, poc/page/puller.py, poc/page/seal.py, poc/page/visit.py, poc/page/page-server.sh, poc/poc-page.sh, poc/test_page.py, poc/test_page_token.py]
runbooks: [docs/HOST-YOUR-OWN.md]
tags: [pagina-publica, admision, anti-bot, api, caddy, puller, opcional, whats-new, asciinema]
---

# The public page: let strangers ask for a place by themselves

## Do I need it?

**No, unless you run a pool open to people you cannot contact.** The page is **optional**. It exists for one case: a public demo where anybody on
the internet asks for a place on their own, with nobody in between. To play with people you know, what is already there is enough and costs nothing more.

| Your case | Use | What it adds | What it costs you |
| :--- | :--- | :--- | :--- |
| friends, a LAN party | `mesh host invite <name>` and send the bundle privately ([HOST-YOUR-OWN.md](HOST-YOUR-OWN.md) section 2) | nothing to run | nothing |
| a course or a closed group | the list with manual approval (`mesh host request` / `approve`), or the automatic tick (B1) with **you** delivering each bundle ([ADMISSION.md](ADMISSION.md)) | limits per person, a waiting list, expiry at the hour; the tick needs no human | a timer on your host |
| a demo open to the internet, strangers you cannot reach | the tick (B1) **plus this page** | strangers ask, wait, collect and join by themselves (a browser, a script or an agent) | a public server with TLS (it can be the lighthouse's), a second timer on your host, more attack surface: read the threat model in [ADMISSION.md](ADMISSION.md) ("B2: threats and their tests") before you open it |

What the page never adds: a credential on the public server. The CA, the join tokens and the Kubernetes API stay with you; the page only keeps a
list and opaque sealed bundles that only each visitor can open.

The page is not the host's console. The host console ([CONSOLE.md](CONSOLE.md)) runs on the host, on its loopback, and is reached
through an SSH tunnel; it is never on the page server and never public. The page still holds no credential: its puller, on the host,
runs the engine directly and never through the console's daemon.

## How it works

```mermaid
sequenceDiagram
  autonumber
  participant V as visitor (browser, script or agent)
  participant P as public server: Caddy + page (no credential)
  participant H as your host: puller + mesh + CA
  V->>V: own keys: nebula-cert keygen, openssl genpkey X25519 (private halves stay)
  V->>P: GET /api/v1/challenge, solve the proof of work
  V->>P: POST /api/v1/requests (name, two public keys, solved challenge)
  P-->>V: claim code, shown once (the page keeps its hash)
  H->>P: every minute, outbound only: GET /api/v1/puller/intake
  H->>H: check everything again, mesh host request; the tick approves within the pool's limits
  H->>P: POST /api/v1/puller/report: positions, estimates, the bundle sealed to the visitor's key
  V->>P: POST /api/v1/requests/status (claim code): position, estimate
  V->>P: POST /api/v1/requests/claim (claim code): the sealed bundle, once
  V->>V: open it with the seal key, add its own host.key, sudo edge-mesh join
  Note over H,V: at the end of the lease the tick expels the node; the page says "ended"
```

The pieces, all in `poc/page/`, Python standard library only: `page.py` (the page), `puller.py` (your host's side), `seal.py` (key checks and the
sealed envelope: X25519 + HKDF-SHA256 + AES-256-CTR + HMAC-SHA256, through `openssl`), `visit.py` (the visitor's side), `live.py` and `streamer.py` (the live page and your host's streamer: [LIVE-PAGE.md](LIVE-PAGE.md)), `page-server.sh` (install it
on a server), `news.py` (What's new: checks the release files and builds that page), `whatsnew/` (one JSON per release and its `.cast` and `.gif`
recordings; their filtered sources in `whatsnew/<version>/rec/` are never deployed, and `whatsnew/showcase.py` makes the recordings), `static/`
(four scripts: the browser's proof of work, What's new, the live page and the vendored asciinema player; two stylesheets: the page's and the player's;
`VENDOR.md` pins the player), `deploy/` (the systemd units and the Caddy site).

## Requirements

- **Your host** already runs a game with the automatic tick (`mesh host auto on` and its timer, [HOST-YOUR-OWN.md](HOST-YOUR-OWN.md) "The automatic
  pool") and has `python3` and `openssl`. A lighthouse on a public server ([HOST-YOUR-OWN.md](HOST-YOUR-OWN.md) "A public lighthouse").
- **A public server** with `python3` (Ubuntu 24.04 or similar, systemd), a DNS name that points at it (`page.example.org` here) and TCP 443 (and 80
  for ACME) open. It can be the lighthouse's server. Caddy: yours if it already runs one with `import /etc/caddy/conf.d/*.caddy` in its Caddyfile,
  or `--with-caddy` installs a pinned one. The Caddy site sets the body size limits per route (16 KB for visitors, 512 KB for the puller's report), so they hold on a Caddy that was already there; Caddy has no per-site body timeout, so on a Caddy that was already there add `servers { timeouts { read_header 10s read_body 30s } }` to its global options (the page's own 20 s deadline per request covers a dripping body either way). Any other reverse proxy works if it terminates TLS, limits and times the request body the same way, replaces `X-Forwarded-For` with the client's address
  and forwards to `127.0.0.1:8088`.
- An ssh command that runs as root there, for example `ssh -i ~/.ssh/server admin@page.example.org sudo`.

## Set it up

From the repository's `poc/` directory on your host:

```bash
SSH="ssh -i ~/.ssh/server admin@page.example.org sudo"
./page/page-server.sh install --ssh "$SSH" --site page.example.org         # the page, its unit, the Caddy site (add --with-caddy if it has none)
./page/page-server.sh puller-token --ssh "$SSH"                             # the token is made HERE (.state/page/puller.token, 0600); only its SHA-256 goes there
./page/page-server.sh verify --ssh "$SSH" --site page.example.org         # ok: page service active ... ok: the puller's token is accepted (200), tested from here
python3 page/puller.py run --url https://page.example.org --token-file .state/page/puller.token   # puller: open | listed 0 | ... (the page opens)
```

Every phase is idempotent: run it again and it prints no `changed:` line. Then the puller's timer on your host, a minute apart from the tick
(`poc/page/deploy/emesh-page-puller.service` and `.timer`: copy them to `/etc/systemd/system/`, replace `<your user>`, `<the clone>` and the address):

```bash
sudo cp page/deploy/emesh-page-puller.service page/deploy/emesh-page-puller.timer /etc/systemd/system/
sudoedit /etc/systemd/system/emesh-page-puller.service                     # your user, the clone, https://page.example.org
sudo systemctl daemon-reload && sudo systemctl enable --now emesh-page-puller.timer
journalctl -u emesh-page-puller -n 5                                        # puller: open | listed 1 | refused 0 | ready 0 | ...
```

The puller's caps, besides the pool's own limits: `--max-per-run 10`, `--max-per-hour 30`, `--max-waiting 20` (a compromised page can at most fill
your list up to these). The page's own limits (proof-of-work difficulty, requests per address, cooldown, a global ceiling per hour, wrong claim codes
per address, body size, connections) are in `poc/page/page.yaml`, installed as `/opt/k8s-lan-party-page/page.yaml`.

## See it, open it, close it

- With your eyes: `https://page.example.org/`: free places, the length of the list, when the next place frees, the form, and "where am I?" with a claim code.
- From a script: `curl -s https://page.example.org/api/v1/status`.
- **Closed** shows (and new requests get 503) when any of these holds: you ran `mesh host panic` (the next puller run reports it and pulls nothing), the
  puller has not reported for 5 minutes (your host or its timer is down), or the operator switch on the server:
  `./page/page-server.sh close --ssh "$SSH"` (and `open`). `mesh host panic --clear` plus one puller run reopens it.
- Take it away: `./page/page-server.sh remove --ssh "$SSH"` (the page, its unit, its state and its Caddy site; `--with-caddy` also removes the Caddy parts this script
  installed, as its marker `/etc/caddy/.k8s-lan-party-installed` says, and never a Caddy that was already there), then `sudo systemctl disable --now emesh-page-puller.timer` on your host.

## For visitors: the same flow from a browser, a script or an agent

The visitor's machine needs `python3`, `openssl`, `nebula` and `nebula-cert` (in the Nebula release) and `k3s` ([JOIN.md](JOIN.md) "Install"), plus
`poc/page/visit.py` and `poc/page/seal.py` from this repository. With `visit.py`:

```bash
python3 visit.py keygen ./mykeys                                    # host.key/host.pub (Nebula), seal.key/seal.pub; the private keys stay here
python3 visit.py request https://page.example.org myname --keys ./mykeys   # proof of work, then: Claim code: ABCDE-... (also in ./mykeys/claim-code)
python3 visit.py status https://page.example.org --keys ./mykeys    # myname: in the list, position 2 of 3; estimated around 2026-10-28T16:05:00Z
python3 visit.py wait https://page.example.org --keys ./mykeys      # polls; when ready: collects once, opens, checks, prints the join line
sudo edge-mesh join ./mykeys/myname --accept-golden-rule
```

Keep `wait` running: once your place is ready the bundle must be collected and used within 8 minutes (its join token dies then). In a browser the page
does the proof of work in JavaScript; you paste the two public files and get the claim code, and then collect with `visit.py wait --code <code>` on
the machine that has the keys (the bundle opens only there).

The same with curl (what `visit.py` does; `python3` only reads JSON and solves the puzzle):

```bash
PAGE=https://page.example.org
curl -s $PAGE/api/v1/status
C=$(curl -s $PAGE/api/v1/challenge)
CH=$(printf %s "$C" | python3 -c 'import json,sys; print(json.load(sys.stdin)["challenge"])')
BITS=$(printf %s "$C" | python3 -c 'import json,sys; print(json.load(sys.stdin)["difficulty"])')
NONCE=$(python3 visit.py pow "$CH" "$BITS")
python3 -c 'import json,sys; print(json.dumps({"name": sys.argv[1], "nebula_public_key": open("mykeys/host.pub").read(),
  "seal_public_key": open("mykeys/seal.pub").read(), "challenge": sys.argv[2], "nonce": sys.argv[3]}))' myname "$CH" "$NONCE" >req.json
curl -s -H 'Content-Type: application/json' --data @req.json $PAGE/api/v1/requests          # {"claim_code": "ABCDE-...", ...}
curl -s -H 'Content-Type: application/json' -d '{"claim_code": "ABCDE-..."}' $PAGE/api/v1/requests/status
curl -s -H 'Content-Type: application/json' -d '{"claim_code": "ABCDE-..."}' $PAGE/api/v1/requests/claim >claim.json
python3 -c 'import json; json.dump(json.load(open("claim.json"))["sealed"], open("sealed.json", "w"))'
python3 visit.py open ./mykeys sealed.json                                                    # bundle: mykeys/myname; join: sudo edge-mesh join ...
```

`make poc-page` runs these exact calls (G11, the decoy) next to `visit.py` (the visitor).

## What's new: each release, told as a game

`/whats-new` on the same page (linked from the top of `/`) tells every release from both sides: the **player** who lends a machine for an
hour (reads the page, makes keys, asks, waits, collects, `edge-mesh join`, runs a pod, is expelled) and the **host** who runs the pool (the
request arrives, the tick admits, `kubectl get nodes`, the countdown, the reap). Each side has a recording you can replay, then one card
per feature of the release (what, why, the command) and the history of every release with its issues.

- **One page per release:** `/whats-new` is the index (the newest release in full, then every release with a link to its page and to its
  notes on GitHub); `/whats-new/<version>` (for example `/whats-new/v0.2.0-poc`) is a stable link to one release, with older / all releases /
  newer. The routes are the exact paths built from the checked versions when the page starts: anything else, a traversal included, is a
  404. A release with no run of its own can show the recordings it changed (`"recordings_from": "v0.2.0-poc"`, as v0.2.1-poc does).
- **Expected errors say so:** some red lines are the point of the demo (a guest gets 403 outside its namespace; after the lease its API calls
  time out and Nebula refuses its revoked certificate). `poc/page/whatsnew/annotations.json` is a versioned table of rules: `showcase.py
  build` adds a yellow `# expected: ...` line before each line a rule matches, and keeps a long run of one kind of line (the expelled node's
  k3s retrying) to its first line plus `... (N lines of ...)`. It only adds lines: the real output in `rec/` is never edited, and every
  release inherits the table. `poc/test_whatsnew.py` fails when a `Forbidden` or `Unable to connect` line has no `# expected` in the two
  lines before it. Each recording's caption also says, in one sentence, which errors you will see and why they are good.

- **Data, not code:** `poc/page/whatsnew/<version>.json` (the story, the cards, the links) and `poc/page/whatsnew/<version>/*.cast`. `news.py`
  checks them when the page starts (a bad link or a missing recording stops it) and builds the HTML once; nothing on that page reads a
  request into a file name.
- **What you just saw, and where it is used for real (issue #77):** each release page ends with a card per feature the release introduced
  (concept, analogy, real-world use, where it was seen), listed in `releases:` of `docs/FEATURES.yml`. `poc/page/whatsnew/learn.json` is
  generated from that catalog (`make learn`; `showcase.py learn` does the same), `news.py` reads it at start and renders it with the page's
  own classes: no script, style or source is added, so the CSP is unchanged. `docs/LEARN.md` has the same text for every feature.
- **The recordings are real and made by script:** `make showcase` runs `poc-page` with `SHOWCASE=poc/.showcase` (`make showcase-doom` and
  `make showcase-console` do the same with `poc-doom` and `poc-console`; the console's run adds three story-only steps after its checks,
  KS1-KS3: carol approved and expelled by panic from the web console); the run writes the
  visitor's and the host's screens with their times, and only a run where every step passed becomes a recording. `showcase.py redact`
  removes what must never be published (public IPs, k3s tokens, JWTs, claim codes, keys, long base64, fingerprints, UUIDs, your clone's
  path, the run's state dir, and any home directory such as `/home/<user>`, which would name you and your machine's layout) into `rec/*.tsv`; `showcase.py build` turns them into asciicast v2 files, the pauses longer than 2 s shortened (and those over a minute
  say how long they really were). A text transcript (the AWS run of 2026-11-03, `rec/aws.txt`, already masked by hand when it was taken) goes
  through the same filter. `poc/test_whatsnew.py` rebuilds every `.cast` from its source and fails on one byte of difference, and scans
  every file with the filter's patterns: one leak fails it.
- **A game screen is a GIF, not a video:** a release may list `"media"` (file, title, alt, caption) in its JSON: a `.gif` made by the run itself
  (`make showcase-doom`: the automated Doom client's virtual screen, captured by ffmpeg inside the pod, 320x200, 48 colours, under 5 MiB). It is an
  `<img>` of this page's own server, so it needs `img-src 'self'`, which the CSP already has: no `media-src`, no new source, no new route
  family (`/whats-new/<version>/<file>.gif`, exact keys like the casts). `news.py` refuses a name that is not `<name>.gif`, a file that is not a
  GIF or is over 5 MiB, and a listed file that does not exist; `poc/test_whatsnew.py` scans the text blocks of every GIF with the filter's patterns,
  proves the scan sees a planted leak, and checks the headers and that the `<img>` loads from `/` only. The pixels are the game only (the player's
  name and the map): the run shows no console and no address (the test cannot read pixels, the recording step does not draw anything else).
- **Nothing from another site:** the player is asciinema-player 3.17.0, served from `/static/` (its SHA-256 in `poc/page/static/VENDOR.md`,
  checked by the test). It runs a terminal emulator compiled to WebAssembly, so `/whats-new` sends the page's CSP with
  `'wasm-unsafe-eval'` added to `script-src` (it lets the browser compile WebAssembly, not evaluate JavaScript); every other route keeps the CSP
  unchanged. No cookie, no tracker, no font or script from a CDN.
- `page-server.sh install` copies the release files and recordings (never `rec/`) and removes the ones that are gone; `verify` checks that
  `/whats-new` answers with that CSP, that every release page `/whats-new/<version>` answers 200, and every recording they list.

## The API, version 1

Stable: within `/api/v1` fields are only added, never renamed or removed; a breaking change is `/api/v2`. Every body is JSON (`Content-Type:
application/json`, at most 4096 bytes for visitors), **exactly** the fields listed (an unknown or duplicated field is a 400). Every answer is JSON
with `Cache-Control: no-store` and the security headers; errors are `{"error": "<word>", "message": "<sentence>"}`, with `Retry-After` on 429. No
cookies, no CORS headers (a browser on another site cannot call it), no CAPTCHA: the same limits hold for people, scripts and agents.

| Endpoint | Who | Send | 2xx answer | Errors |
| :--- | :--- | :--- | :--- | :--- |
| `GET /api/v1/status` | anyone | | 200 `open`, `closed_reason`, `slots_total`, `slots_used`, `slots_free`, `waiting`, `eligible`, `lease_seconds`, `next_end_in_seconds` (list), `reported_at`, `difficulty`, `api` | |
| `GET /api/v1/challenge` | anyone | | 200 `challenge`, `difficulty`, `expires_at`, `algorithm` (`sha256-leading-zero-bits`), `solve` | |
| `POST /api/v1/requests` | a visitor | `name`, `nebula_public_key` (PEM `NEBULA X25519 PUBLIC KEY`), `seal_public_key` (PEM X25519 `PUBLIC KEY`), `challenge`, `nonce` (1 to 20 digits: `sha256(challenge + ":" + nonce)` has `difficulty` leading zero bits) | 201 `claim_code` (shown once), `name`, `state` = `received`, `message` | 400 `bad-request`, `bad-json`, `bad-name`, `bad-key`, `bad-pow`; 403 `bad-pow`, `pow-expired`; 409 `pow-used`, `already-asked`, `name-taken`, `key-taken`; 411, 413, 415; 429 `rate`, `cooldown`, `busy`; 503 `closed`, `full`, `busy` |
| `POST /api/v1/requests/status` | the visitor | `claim_code` | 200 `name`, `state`, `message`, and when they apply `position`, `of`, `eta`, `eta_in_seconds`, `lease_end`, `reason` | 400; 404 `unknown`; 429 `too-many-tries` |
| `POST /api/v1/requests/claim` | the visitor | `claim_code` | 200 once: `state` = `ready`, `name`, `sealed` (`v`, `alg`, `epk`, `ct`, `mac`), `lease_end`, `join` | 409 `not-ready`; 410 `gone` (collected, ended, expired, closed); 404; 429 |
| `GET /api/v1/puller/intake` | your puller (`Authorization: Bearer <token>`) | | 200 `intakes`: `id`, `name`, `ip`, `nebula_public_key`, `seal_public_key`, `received_at` (at most 20) | 401, 429, 503 `no-puller` |
| `POST /api/v1/puller/report` | your puller | `closed`, `status` (`slots_total`, `slots_used`, `waiting`, `eligible`, `lease_seconds`, `next_ends`), `updates` (`id`, `state`, `position`, `of`, `eta`, `reason`, `lease_end`, `sealed`), optionally `panel` (only when the host publishes it, [PANEL.md](PANEL.md)) | 200 `applied`, `ignored` | 400 `bad-report`, 401, 429 |
| `GET /api/v1/panel` | anyone | | 200 `live` (the host reports now), `at`, `fields` (counts and yes/no only, the list of `poc/page/panelspec.py`), `groups` (titles, labels, learn blocks), `api` ([PANEL.md](PANEL.md)) | |
| `GET /api/v1/live` | anyone | | 200 `live`, `since`, `players` (a count, no names), `viewers` (an estimate), `views` (`view` and the in-game `name` it follows, #120), `api` (the live page, [LIVE-PAGE.md](LIVE-PAGE.md)) | |
| `GET /api/v1/live/frame` | anyone | `?view=N` (0-3; none is 0) | 200 that view's last frame (`image/jpeg`, kept in memory only) | 400 `bad-view`; 404 `offline` (or that view is not on the air); 429 `rate` (4 a second per origin for each view on the air), `busy` (120 a second in total) |
| `POST /api/v1/live/frame` | your streamer (`Authorization: Bearer <stream token>`, not the puller's) | a JPEG (`Content-Type: image/jpeg`, at most 256 KiB and 640x400); `?view=N`; `X-Live-Players`: a count; `X-Live-View-Name`: the in-game name it follows | 204 | 400 `not-a-jpeg`, `too-big-picture`, `bad-view`, `bad-name`; 401; 411; 413; 415; 429; 503 `no-stream` |
| `POST /api/v1/live/offline` | your streamer | | 204 | 401, 429, 503 |
| `GET /api/v1/live/drive` | anyone (#122, [LIVE-PAGE.md](LIVE-PAGE.md) "Drive a robot") | the `drive` cookie, if any | 200 `open`, `robots`, `busy`, `keys`, `session` (the caller's own: `robot`, `left`, `renewable_until`, `hold`; else null) | |
| `POST /api/v1/live/drive` | a visitor | `robot` (`robot-a` or `robot-b`), `challenge`, `nonce` | 201 `session`, `keys`; sets the `drive` cookie (HttpOnly, Secure, SameSite=Strict, path `/api/v1/live/drive`) | 400 `bad-request`, `bad-robot`; 403 (challenge, or another site's `Origin`); 409 `one-each`, `busy`; 429 `rate`, `rest`; 503 `closed`, `off` |
| `POST /api/v1/live/drive/keys` | the visitor (cookie, same address) | `hold`: a list from `up down left right fire use strafe-left strafe-right` | 200 `session` | 400 `bad-keys`; 401 `no-session`; 403 `other-address`; 429 |
| `POST /api/v1/live/drive/renew` | the visitor | `{}` | 200 `session` (3 more minutes, 10 in all) | 401, 403, 409 `idle` |
| `POST /api/v1/live/drive/release` | the visitor | `{}` | 204; the cookie is cleared | 401, 403 |
| `GET /api/v1/live/drive/state` | your streamer (stream token) | `?open=1` or `0` (driving open or not: house open, live on, no panic) | 200 `robots`: each driven robot's `hold` (fresh only) and `left`; never who drives | 401; 429 (4 a second, not the frames' budget) |

The states a visitor sees: `received` (the control plane has not read it yet), `waiting` / `deferred` (in the list; deferred = not eligible yet),
`ready` (collect now), `claimed`, `refused` (with a `reason`), `ended` (the lease is over), `expired` (not taken or not collected in time),
`closed` (the host closed admission).

## Lessons

- 2026-10-28: a page that only shows an IP address (a lab without a name) needs `default_sni` in Caddy: a client that opens `https://<ip>` sends no
  server name. `page-server.sh install --with-caddy` sets it to the site's address.
- 2026-11-04: `incus project create` with no terminal reads the project's YAML from stdin: over ssh it waits forever. Give it `</dev/null`.
- 2026-11-04: asciinema-player 3 needs `'wasm-unsafe-eval'`: without it the recordings stay blank and the console names the CSP. Only `/whats-new` sends it.
- 2026-10-28: the public server is a lighthouse too, and a lighthouse is a member of the mesh: every host now accepts the Kubernetes API, WireGuard
  and VXLAN only from the groups `own`, `friends` and `public` (`issue.sh`), never from the lighthouse; `make poc-page` G10 checks it from the server.

### The host console's local observation (#103)

After a successful report, the puller reads the page's public status and writes `page/last-report.json` in the host's state (0600): only
`at`, `reported_closed` and `page_open`. The last field is null if that observation fails; already delivered updates are not retried for
that reason. Failed reports leave the previous observation dated as it was. No visitor data, address, URL or credential goes into this file.
The console's Public page tab reads only this local observation and displays its age, never a live promise: the page operator's switch or
stale-report closure may have changed it. No new connection from the console and no page control are added. Older pullers without the file
show unknown. See [CONSOLE.md](CONSOLE.md).
