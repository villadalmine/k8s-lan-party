# The match as a Kubernetes resource: Agones

An option of the host's, **off by default** (#207). Without it the house's match ([LIVE-PAGE.md](LIVE-PAGE.md)) is one plain pod.

## What Agones is

[Agones](https://agones.dev) is an open source add-on for Kubernetes that runs game servers. The name comes from the Greek *agōn*, a contest.

Kubernetes runs programs in pods, and knows one thing about each: whether the program is running. For a web server that is nearly enough: every copy
is the same, and one can be stopped at any time while another answers. A game server is not like that:

- **The players are inside it.** The match lives in that program's memory. Stop it, and everybody is thrown out.
- **Running is not the same as working.** A server that hangs is still "Running", and nobody can play.
- **Empty and full look the same.** Kubernetes cannot tell which one is safe to replace.

Agones adds the missing word, *match*, to the cluster. You no longer ask Kubernetes for a pod: you ask for a match, and it has a state that says
whether somebody is playing.

| Piece | In plain words | Here | The Kubernetes idea it teaches |
| :- | :- | :- | :- |
| `GameServer` | one match, and how it goes | the house's Doom match | a custom resource: a new kind of object, beside pods and services |
| `Fleet` | "I always want this many matches" | one | like a Deployment, but it never deletes a match somebody plays |
| the controller | who reads the two above and makes them true, all the time | on the host's own machine | the control loop, the idea all of Kubernetes is built on |
| the SDK | how the game tells Agones how it goes | a small program of ours beside the server | health that comes from the program and not from a port |

Think of a bowling alley: a lane is always kept ready, and nobody is sent off theirs because the shoes were renewed.

## The life of a match

```mermaid
stateDiagram-v2
    [*] --> Ready: the server answers
    Ready --> Allocated: a person joins
    Allocated --> Ready: the last person leaves
    Ready --> Unhealthy: no answer for about 15 s
    Allocated --> Unhealthy: no answer for about 15 s
    Ready --> [*]: a new version takes its place
    Unhealthy --> [*]: replaced by another match
```

- **Ready:** the match works and only robots play. It may be replaced.
- **Allocated:** a person plays. A new version waits for them.
- **Unhealthy:** the server hangs or died. The Fleet notices that it has no match, and makes another.

An example. You upgrade the game while a friend plays. With a plain pod you stop the match, and your friend is out. With Agones you
run `mesh host house start`: the match is Allocated, so nothing happens to it. Your friend leaves, the match is Ready, and the new version takes its place.

**Do you need it?** To play with friends, no: the plain pod is enough, and asks for less. Turn it on to learn how Kubernetes is taught something
new, or if your house is always open and you do not want to watch it. Studios use Agones to run many matches at once and to ask for a free one; here
there is one match, and that part is not used.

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
