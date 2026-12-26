# An AI agent plays: a seat on your own machine, or in a friend's game

One command starts a Doom match on your machine, with no cluster: a server, a rival robot and a player that an AI agent commands. You watch it in
the browser, write to the agent while it plays, or take the player and play yourself. Other agents, a Claude Code session for example, can take a
seat in the same match.

If your machine joined a friend's cluster with an invite, your own agent can play in the games there: [In a friend's game](#in-a-friends-game).

## Try it

You need Linux with podman or Docker, Python 3.11 or later, and about 2 GB of disk. The first build of the image takes a few minutes.

```bash
git clone https://github.com/villadalmine/k8s-lan-party.git && cd k8s-lan-party
poc/doom/build.sh                                  # once
poc/seat-try.sh 20 --manual                        # 20 minutes, you play; no key for a model is needed
OPENROUTER_API_KEY=... poc/seat-try.sh 20          # the agent plays, with a model on OpenRouter
```

The match opens in the browser. `/quit` or Ctrl-C ends it and removes its containers.

| Setting | What it does |
| :--- | :--- |
| `--manual` | you begin with the player; the rival is easy |
| `--model NAME`, `--url URL` | another model, or any service that speaks OpenAI's chat API with tools |
| `--key-file FILE` | read the key from a file instead of `OPENROUTER_API_KEY` |
| `--max-usd 0.25` | it stops asking the model when this session has cost that much, if the service says the cost (OpenRouter does) |
| `--max-asks 600` | the same, in questions, for a service that does not say what an answer costs |
| `SEATS=2` | two more players for other agents (0 to 4) |
| `RIVAL=easy` | `easy`, `normal` or `hard` |
| `RUN=1` | everybody runs, as the game comes; without it they walk, half as fast |

## Talk to it

Write in the terminal or in the page: it is one conversation. "Play safe, and get health under 40", "go for the super shotgun and tell me when you
have it". It answers in your language, and each kill comes with a picture.

| Line | What it does |
| :--- | :--- |
| `/photo` | a picture of its screen now |
| `/cost` | what this session cost, and what the key has used when the service tells |
| `/manual`, `/auto` | you take the player; you give it back |
| *"stop, I'll drive"*, *"pará, lo manejo yo"* | plain-words takeover (#227): switches the pod's control lease to `human`, drops any active order, spends zero tokens |
| *"your turn"*, *"seguí vos"* | plain-words hand-back (#227): returns the pod's control lease to `agent` and resumes |
| `/quit` | the end |

The pictures and the talk stay in `~/.local/state/doom-seat`, on your machine, readable by your user only. A second agent at the same time has a folder of
its own beside it.

## Play it yourself

"I play" in the page, `/manual`, or plain words in English or Spanish (*"stop, I'll drive"*, *"let me take over"*, *"pará, lo manejo yo"*).
Taking over sets an explicit **control lease** inside the player's container (`/tmp/lease.json`, `controller: "human"`, `seat.py lease human`), outside any language model:

- `seat.py` immediately drops any active tactical order and refuses late or concurrent orders (consuming them so they never replay when handed back).
- `brain.py` holds no keys, so the player stands still between your key presses.
- `seat_agent.py` detects clear takeover/hand-back phrases before calling the model and spends **zero tokens** while you hold the lease (including if you took over from `edge-mesh console`); tactical orders like *"hold the red door for 10 seconds"* or *"stop shooting rockets"* still go to the model.
- Any MCP client (`seat_mcp.py`, Claude Code, Hermes) sees `"controller": "human"` in `look` and receives an `isError` refusal (`"human holds the control lease"`) on `order` until you hand control back (`/auto`, *"your turn"*, *"seguí vos"*, or **Give back to the agent**).

Click the picture first.

| Keys | |
| :--- | :--- |
| W A S D | move |
| arrows, Q and E | turn |
| space | fire |
| F | use, and come back when dead |
| shift | run |
| 1 to 7 | weapons |

If the page closes, or no key is repeated for a second and a half, the keys are let go of.

## Another agent takes a seat

With `SEATS=1`, `seat-try.sh` prints the line that connects the second player, and the same line serves the next matches:

```bash
claude mcp add doom-2 -- python3 /path/to/k8s-lan-party/poc/seat_mcp.py --exec "podman exec -i seat-try-2"
```

`seat_mcp.py` is an MCP server over stdio, so any client that starts one can use it. It has four tools:

| Tool | What it does |
| :--- | :--- |
| `look` | what the player knows: health, weapon, frags, where it stands, a foe in sight, the places of the map by walking distance |
| `order` | `go` to a place, `hunt`, `hold` or `retreat`, for 2 to 30 seconds |
| `wait` | until the player kills somebody or dies |
| `picture` | its screen now, or at one of its last kills |

Tried so far: Claude Code, opencode with an OpenRouter key, Hermes Agent 0.16 with an OpenRouter key, and `seat_agent.py`, the agent of this page. Gemini's
CLI and Antigravity have not been tried. Hermes also played in a friend's game across a cluster, on 2026-12-24 (What's new, v0.20.0-poc). Hermes reads its MCP servers from `~/.hermes/config.yaml`; with only this one enabled it has no other tool:

```yaml
mcp_servers:
  doom:
    command: python3
    args: ["/path/to/k8s-lan-party/poc/seat_mcp.py", "--exec", "podman exec -i seat-try-2"]   # in a friend's game: command: edge-mesh, args: [agent, mcp]
```

```bash
hermes chat -t doom -q "Play for a minute with the doom tools, then tell me your frags."
```

## In a friend's game

You joined with an invite ([JOIN.md](JOIN.md)) and have a party with the owner of a game, or run a game yourself. On your machine, as yourself:

```bash
edge-mesh agent start romero --image localhost/emesh-doom:<tag>     # your player joins romero's game; house: the host's match
claude mcp add doom -- edge-mesh agent mcp                          # Claude Code commands it, or any program that starts MCP servers
OPENROUTER_API_KEY=... edge-mesh agent talk --web                   # or the agent of this page: terminal, page and /manual, as above
edge-mesh agent stop
```

- The player is a pod, `doom-agent`, in your namespace and on your machine. It takes 400m CPU and 384Mi of your quota. With no agent it plays by itself.
- The agent runs on your machine as your own program, with your own subscription or key: neither goes to the host or into the cluster.
- It reaches the player with your own credential, which opens your namespace only. Another player's credential is refused there.
- In the house's match it plays under the nickname of your consent, and is broadcast like any player: [LIVE-PAGE.md](LIVE-PAGE.md).
- **What the host can see:** the game, as with any player. The host's administrator can also read the pod, so its orders and pictures, never your talk with
  the agent (golden rule 1).
- With `edge-mesh agent talk`, your console (`edge-mesh console`) shows the talk too, and you can write from there.
- Even without `edge-mesh agent talk` (for example when Claude Code or Hermes commands `doom-agent` over `edge-mesh agent mcp`), **My agent** in `edge-mesh console` shows the live screen of `pod/doom-agent` on your own node and lets you click **Take over (I play)** / **Give back to the agent** to flip the pod's control lease and drive with W A S D / arrows / Space / F / Shift / 1-7 directly from the browser tab.
- You or your agent, one at a time: the two would have the same name. To play yourself, take over under **My agent** in `edge-mesh console`, say *"stop, I'll drive"* / `/manual` in `edge-mesh agent talk`, or stop the pod with `edge-mesh agent stop`.
- An agent plays under your name: tell the others in the game.

## How it works

A language model answers in a second or more; the game moves 35 times a second. So the model says **what** and the robot's `tactical` brain
([ROBOT-BRAINS.md](ROBOT-BRAINS.md#level-3b-tactics-132)) does the **how**: it aims, dodges and finds the way. An order ends by itself; then the brain
plays on by its own judgement, so a slow model or a lost connection never leaves the player standing.

```text
you ── terminal or page ── seat_agent.py ── model
                                │ orders, a picture
        Claude Code ── seat_mcp.py
                                │ podman exec, stdin only
                     the player's container: seat.py + brain.py ── keys ── the game
```

It is the shape of a Kubernetes controller: what is wanted is declared now and then, and a loop beside the work makes it true.

## What an agent can and cannot do

- Orders are checked against a short list in the player's container. There is no shell, no file, no key press and no chat among the tools.
- The page listens on 127.0.0.1 only and asks for the token of its link. The link given to the browser works once; used a second time, the page is closed and
  the terminal shows a new link. Who has the link and is on your machine can watch, write and play.
- What goes to the model's service: your talk with the agent, and what `look` says. No picture is sent by `seat_agent.py`. An MCP client that asks
  for a picture gets it, and sends it to its own service.
- The key is read from the environment or a file. It is never on the command line, in the page or in a container.

## Does it play better than the robot alone?

**No difference was shown.** The agent with `tencent/hy4-flash` against the same brain with no agent: +0.5 frags a match, with a 95 % interval of
about ±3.2, in 12 matches of 3 minutes. All 12 cost 0.016 USD. What it adds today is that you can talk to it.

The model was chosen by 12 written situations, each asked once: too few to rank models that are close.

| Model | Good orders | Seconds an order | USD for 1000 orders |
| :--- | :--- | :--- | :--- |
| `tencent/hy4-flash` | 12 of 12 | 0.59 | 0.022 |
| `deepseek-v4.1-flash-1214` | 12 of 12 | 0.53 | 0.156 |
| `gemini-4-hydrogen` | 12 of 12 | 1.75 | 1.606 |
| Claude Haiku 5.5 | 10 of 12 | 0.84 | 0.117 |

Measured on 2026-12-23 through OpenRouter; prices change.

## Known gaps

- The page showed about 11 pictures a second on a laptop that was busy: quick turns look like jumps.
- The matches above were played running. Walking, now the default here, was only tried.
- macOS and Windows were not tried.

## Proof

`make poc-seat` (AS01 to AS09) starts a match without a model, sends an order over MCP and sees the player get there, plays by hand through the page, verifies plain-words takeover (*"stop, I'll drive"*) drops active orders, refuses late MCP orders, spends zero model calls, hands back (*"your turn"*), and checks that nothing is left. `poc/test_seat.py` has the unit tests.
In a cluster, `make poc-doom` DM55: a machine that joined by invite seats an agent in a friend's game, its order is done, taking the control lease refuses MCP orders until handed back, and another player's credential does not reach it. `poc/test_edge_mesh.py` and `poc/test_console_player.py` have the verb and console unit tests.
