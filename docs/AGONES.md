# The match as a Kubernetes resource: Agones

By default the house's match ([LIVE-PAGE.md](LIVE-PAGE.md)) is one plain pod. Kubernetes keeps a pod running, and knows nothing about games: it cannot
tell a server that hangs from one that works, nor an empty match from a full one. [Agones](https://agones.dev) teaches it, with resources
of its own. This is an option of the host's, **off by default** (#207).

| Piece | Here | The idea |
| :- | :- | :- |
| `GameServer` | the match, with a state: Ready, Allocated, Unhealthy, Shutdown | a custom resource and the controller that keeps it true |
| `Fleet` | one match always there | like a Deployment, but it never deletes a match somebody plays |
| the SDK | our hook tells Agones, from inside the pod, how the match goes | health that comes from the program and not from a port |

Think of a bowling alley: a lane is always kept ready, and nobody is sent off theirs because the shoes were renewed.

## Turn it on, and back

```sh
mesh host house stop                                    # if a match runs
mesh host house engine agones --accept-cluster-wide     # installs Agones on your own machine
mesh host house start
mesh host house status                                  # match doom-... Ready: nobody plays but the robots

mesh host house stop && mesh host house engine pod      # back: Agones is removed, nothing of it stays
```

Everything else is the same: the robots, the views, the parties, the live page, `house mode`, `house stop`.

## What it changes

| What happens | With Agones | A plain pod |
| :- | :- | :- |
| The server hangs, its pod still "Running" | noticed, and another match takes its place | nobody notices |
| The server dies | another match | the container starts again |
| A new version (`mesh host house start` after an upgrade) | waits until nobody plays | stop and start: whoever plays is cut off |

The first measurements are in [#207](https://github.com/villadalmine/k8s-lan-party/issues/207), and what it costs is in [CAPACITY.md](CAPACITY.md#the-match-under-agones).

A new version also needs its image on the machine, because the pods never pull. Without it `house start` says so and the match stays as it is.
The robots are not people: a match with only robots in it is Ready, and may be replaced. They come back by themselves.
Whoever was in a match that was replaced, robot, view or player, joins the new one within about a minute: Doom's client does not notice that its
server is another one, so ours asks the server whether it is still in.
Once the new version runs, the robots and the views start again on it: `live auto` does it, or the next `mesh host house start`.

## What you accept

- **Its controller may read every Secret of the cluster, and create or delete pods in every namespace.** That is why the command asks for
  `--accept-cluster-wide`. The controller and its webhooks run on a machine of trust `own`, never on a player's ([GOLDEN-RULES.md](GOLDEN-RULES.md), rule 1).
- **The match's pod may reach the API server.** Agones's own container needs it, and the containers of a pod share one network. The account's
  token is in Agones's container only: Agones hides it from the server's, and we hide it from our hook's.
- **That account may list and change every match in the house.** So a match never runs on another player's machine.
- **While your own machine is off there is no match,** and nothing else of the game waits for Agones: it adds no API that the cluster needs.
- **Draining the machine waits for ever while there is a match**, with people in it or not. Stop the house first.

What is left out: Agones's ping and allocator services, each a port open on the machine; its 10 GB of logs; its cleanup job, which
could have run on a player's machine; the disruption budget that, with one replica, only blocks a drain.

## How it works

`poc/agones.sh` installs the Helm chart, trimmed. `poc/agones.py` writes the Fleet and its network rule. Beside the server runs
`poc/doom/match_hook.py`: every two seconds it asks the server what a game launcher asks it (UDP 10666).

- It answers: the hook reports Health. No answer for about 15 seconds, and Agones makes another match.
- Somebody plays (the server's log says who joined and who left): Allocated. Nobody but the robots: Ready.

The match opens no port on the machine (`portPolicy: None`): players come through the Service and their party, as before.

Not here: matches on players' machines, more than one match, asking for a match (`GameServerAllocation`) and an autoscaler.

## The proof

`make poc-agones` (AG01 to AG11, Incus): refused without the flag, installed on the host's machine only, a player joins through a party, a new version waits
for them, a server that hangs and one that dies are replaced, and nothing is left when it is taken back. `poc/test_agones.py` has the parts that need no cluster.
