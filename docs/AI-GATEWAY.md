# The house's language models: one door, a key each, a budget each

A robot, or a player's agent, can ask a language model for help. This page is about where that model is, who may ask it, and how much they may spend.
It is off until the host turns it on.

The host runs one **gateway** on their own machine. Everybody asks the gateway, never the model's server:

```text
 robot-a's pod ── its own key ──┐
                                ├──> gateway (the host's machine) ── the provider's key ──> a model: at home, or on the internet
 a player's pod ── its own key ─┘         counts, and stops
```

- **The provider's key stays in the gateway.** It may be worth money. No robot, player, page or log has it.
- **Each client has a key of its own** that is worth nothing outside this game. It has a budget, and the host can take it away without touching the others.
- **A client asks for a name, not for a model:** `plan`, `talk` or `see`. The host says which model answers each name, and can change it while the clients go on.

## Turn it on

With a model's server of your own, anything that speaks OpenAI's chat API (llama.cpp, vLLM, Ollama). It must listen on the machine's network address, not
only on 127.0.0.1:

```bash
mesh host llm provider home --url http://192.168.1.20:8000/v1
mesh host llm model plan home qwen2.5-7b --free
mesh host llm on
mesh host llm key robot-b                 # its key goes into the house's namespace; nothing to copy
mesh host llm key host && mesh host llm try plan
```

With a paid provider, say what the model costs, in USD per million tokens in and out. The key is read from a file only you can read:

```bash
mesh host llm provider far --url https://openrouter.ai/api/v1 --key-file ~/.config/openrouter.key
mesh host llm model plan far deepseek/deepseek-v4.1-flash --price 0.13,0.59 --extra '{"reasoning": {"enabled": false}}'
```

Give that key a credit limit at the provider too. It is the last stop, and the only one this repository does not control.

| Command (`mesh host llm ...`) | What it does |
| :--- | :--- |
| `status [--json]` | each name and its model, the providers, and what each key spent. Never an address or a key |
| `provider <id> --url U [--key-file F]`, `forget <id>` | write a server down, or forget it |
| `model <name> <id> <model> --price IN,OUT` or `--free` | which model answers a name |
| `on`, `off`, and with a provider's name | the gateway, or that provider only. `off` needs nothing of the provider, and takes its key out of the cluster. The console has the same switches, in **Models** |
| `key <client> [--day-usd N] [--names plan,talk]`, `unkey <client>` | for `robot-a`, `robot-b`, `host` or a player's name. Given again, it is a new key and the old one stops |
| `try <name>` | one question through the gateway, with the host's own key |
| `down` | the gateway and every key away. The providers stay written down |

A player who is kicked loses the key too. The numbers are in [`poc/llm.yaml`](../poc/llm.yaml), and what the host chose stays in the game's state, readable by the host only.

## What stops the spending

| Limit | Default | Past it |
| :--- | :--- | :--- |
| Tokens of a key | 250,000 an hour, 3,000,000 a day | refused (429) until the hour or the day ends, UTC |
| USD of a key | 0.25 a day | the same |
| USD of all the keys together | 1.00 a day | `mesh host llm key` refuses to make one more |
| Questions of a key | 30 a minute | refused (429) |
| Length of a question, and of an answer | 256 kB; 60 or 120 tokens by name | a longer question is refused (413); a longer answer is cut |
| What may be asked | `/v1/chat/completions`, one answer | another path is refused (403): on those the answer's length was not cut (seen with 1.8.1) |

What was spent is kept on a volume, so a new pod of the gateway remembers it.

**What they do not stop:**

- **The question that crosses the limit is answered.** The cost is known only afterwards. Several asked at the same moment all pass, so a key can go a little over.
- **A server that does not say how many tokens it used is not counted**, in tokens or USD. The 30 questions a minute still hold.
- **A price written down wrong is counted wrong.** For OpenRouter the gateway also sends that price as the most it accepts, so a dearer server is not used.
- **A model without a price is refused here**, because the gateway would count it as nothing and never stop it (seen with agentgateway 1.8.1).

## Who can reach what

- The gateway runs only on a machine of the host that is not the control plane ([golden rule 7](GOLDEN-RULES.md)). An admission policy refuses anything else, even a pod that
  asks for a player's machine by name.
- It has no port on the machine, no public address and no permission in the cluster.
- Only pods with the label `edge-mesh/llm: "yes"`, in a namespace the host gave a key to, get through the network. Then the key is checked.
- The gateway reaches the cluster's DNS and the addresses of the providers that are on, and nothing else.
- The key travels as plain HTTP inside the cluster. Between machines the mesh encrypts it.
- **A player's pod runs on that player's machine, so its owner can read that player's key.** That is why it has a budget and is worth nothing elsewhere.

## Why agentgateway

Three were compared on 2026-12-25 for this case: one small host, a few friends, a budget each (#42).

| | agentgateway 1.8, on its own | agentgateway 1.8, with its Kubernetes controller | Agent Router 1.3 (was Envoy AI Gateway), in Kubernetes |
| :--- | :--- | :--- | :--- |
| A budget for each key | in USD and in tokens, kept in a small file | in tokens; its documentation says the one in USD is not applied correctly yet | in tokens |
| What else must run | nothing | its controller; a rate limit service for a budget that several copies share | its controller, Envoy Gateway, and Redis for the budgets |
| Agent-to-agent traffic (v0.24) | yes | yes | yes, with a filter Envoy marks as alpha |

Agent Router can also run on its own (`aigw run`), without Kubernetes. We did not find a budget per key documented for that mode, and did not try it.

So: **agentgateway on its own**, as one Deployment written by `poc/llm.py`. In a trial on a laptop it used about 20 MB of memory.

**What this gives up.** Its settings are a file and not Kubernetes objects, so the Gateway API is not used here. [NETWORKING.md](NETWORKING.md) has where the repository does use it.
With many hosts or several copies of the gateway, the controller would be the better choice.

## Matching a model to a name, and external agents

In-cluster clients ask the gateway for a logical name (`plan`, `talk`, or `see` in [`poc/llm.yaml`](../poc/llm.yaml)), not a provider or hardware box, because those roles have very different latency and concurrency limits:

- **`plan` (`strategist`, `poc/doom/plan.py` — wired today):** asks every 6 seconds from inside the robot's pod for a compact non-streaming JSON order (`go`, `hunt`, `hold`, or `retreat`) and discards any reply older than 4 seconds. Route `plan` to a local GPU (for example a 7B model answering in ~1.7 s) or a fast cloud API with reasoning disabled.
- **`talk` and `see` (reserved names in `poc/llm.yaml`):** `poc/talk.py` currently runs on the host against its own URL (`mesh host talk on --url`), where it enforces client-side concurrency 1 (no queue), accepts prose remarks up to 10 seconds late, drops upstream `429`/`503` responses without retrying, and reads answers as a stream (`stream: true`) so closing a late line frees a small local NPU or CPU immediately instead of holding the next turn for 20 seconds. Reserving `talk` and `see` on the gateway keeps those roles separate from `plan` for future in-cluster clients.
- **External agent harnesses without forking:** only pods with `edge-mesh/llm: "yes"` in a keyed namespace can reach the ClusterIP-only `ai-gateway` Service directly. Any OpenAI- or MCP-compatible agent loop running outside the cluster sits beside a player via `edge-mesh agent mcp` or `poc/seat_mcp.py` ([AGENTS.md](AGENTS.md)) using its own model endpoint—or runs inside a labeled pod in `play-<player>` when it should share the house's gateway budget—keeping personal personas and routing policies out of the cluster scripts.

This boundary carries forward into the next milestones: telling an AI agent in plain words to step aside while a human takes the controls under a pod-enforced control lease and hands them back in **v0.23** (#227), agent-to-agent coordination over parties respecting that human lease in **v0.24** (#217), and sharing GPUs as Kubernetes DRA resources behind the gateway rather than scheduling foreign pods on a GPU node in **v0.25** (#218).

## Proof

`make poc-llm` (LG01 to LG11, Incus) does all of this with a fake model that writes down what it was asked: the gateway runs on the host's machine only, a player's budget
stops the player and not the robot, the count outlives the pod, and the provider's key is found nowhere else. `poc/test_llm.py` has the parts that need no cluster.
