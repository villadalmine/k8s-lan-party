#!/usr/bin/env bash
# The Doom pods of issue #75 part B, as YAML on stdout: pod.sh server|client|watcher <image> ... (the name build.sh printed). They pass Pod Security
# "restricted" (non-root 65534, no capabilities, no service account token), fit the player's quota (a namespace with the server, a probe and a robot: 900m CPU and 768 MiB) and never pull the image:
# it is already on the node (poc/doom/build.sh and poc-doom.sh DM05); only the probe pod, a public image, may pull. Unlabelled = private: the pod runs only on its owner's node.
#   poc/doom/pod.sh server "$IMAGE" | edge-mesh kubectl apply -f -     # doom-server: server.sh on 10666/UDP (then: kubectl expose, see JOIN.md)
#     a third word, team: a team match (#133, server.sh GAME=team)
#   poc/doom/pod.sh client "$IMAGE" | edge-mesh kubectl apply -f -     # doom-client: idle; `kubectl exec doom-client -- client.sh <host> 10666 40 <name>`
#   WATCH_TOKEN=<64 hex> pod.sh watcher "$IMAGE" carmack carmack | edge-mesh kubectl apply -f -  # doom-watch-carmack, follows the target
#   WATCH_TOKEN=<64 hex> pod.sh watcher "$IMAGE" romero host carmack | kubectl -n watch-host apply -f -  # romero's server, follows carmack
#   WATCH_TOKEN=<64 hex> pod.sh player "$IMAGE" romero petersen | edge-mesh kubectl apply -f -  # doom-play-romero: petersen plays romero's game
#     from her browser (#102): frames and keys on 17777, behind the token; the server owner's own game is `pod.sh player "$IMAGE" romero romero`
#     (<server owner> <watcher> [<player to follow>, default the server owner]; the host's watcher is `host`: Odamex name watch-host, D6)
#   poc/doom/pod.sh bot "$IMAGE" a [reflex] | kubectl -n house apply -f -    # doom-bot-a: a robot that plays the house match (docs/LIVE-PAGE.md)
#     for ever, 10 minutes at a time (robot a to d); its brain (#121, brain.py): reflex (the default), pattern, random, tactical, team, detector or strategist; then its side in a team match, blue or red (#133); the house's
#     server and spectator are `server` and `watcher ... house host <bot>`
#   poc/doom/pod.sh agent "$IMAGE" romero petersen | edge-mesh kubectl apply -f -   # doom-agent: petersen's player in romero's game, with a seat
#     for an AI agent (#211, `edge-mesh agent start`); in the house's, the nickname of the consent
#   poc/doom/pod.sh probe "$AGNHOST_IMAGE" | ...                       # doom-probe (only the suite): answers UDP on 10666 with its name, so
#                                                                       # `client.sh --probe` tells an open party from a closed one without joining the game
set -eu
svc_of() { if [ "$1" = house ]; then echo doom.house.svc.cluster.local; else echo "doom.play-$1.svc.cluster.local"; fi; }   # the house's own namespace
case "${1:-}" in
  server) name=doom-server cmd=server.sh
    case "${3:-dm}" in dm) ;; team) cmd='/bin/sh, -c, "GAME=team exec server.sh"' ;; *) echo "a match is dm or team" >&2; exit 2 ;; esac   # #133
    port=10666 pull=Never cpu=300m mem=256Mi ;;
  client) name="${3:-doom-client}" cmd="sleep, infinity" port= pull=Never cpu=400m mem=384Mi ;;
  watcher)
    target="${3:?target player}"; watcher="${4:?watcher identity}"; follow="${5:-$target}"; view="${6:-}"   # view: a second spectator's suffix (the house's views, #120)
    [[ "$target" =~ ^[a-z][a-z0-9-]{1,19}$ && "$watcher" =~ ^[a-z][a-z0-9-]{1,19}$ && "$follow" =~ ^[a-z][a-z0-9-]{1,19}$ ]] || { echo "invalid player name" >&2; exit 2; }
    [[ -z "$view" || "$view" =~ ^[a-z0-9]{1,8}$ ]] || { echo "invalid view suffix" >&2; exit 2; }
    [[ "${WATCH_TOKEN:-}" =~ ^[a-f0-9]{64}$ ]] || { echo "WATCH_TOKEN must be 64 lowercase hex characters" >&2; exit 2; }
    name="doom-watch-$target${view:+-$view}"; # every argument quoted: a bare 10666 is a YAML number (the API refuses a command that is not all strings), and a player may be called `no` or `true`
    cmd="/usr/local/bin/watch-client.sh, \"$(svc_of "$target")\", \"10666\", \"$follow\", \"$watcher\""
    port=17777; pull=Never; cpu=300m; mem=256Mi ;;
  player)
    target="${3:?server owner}"; player="${4:?player}"
    [[ "$target" =~ ^[a-z][a-z0-9-]{1,19}$ && "$player" =~ ^[a-z][a-z0-9-]{1,19}$ ]] || { echo "invalid player name" >&2; exit 2; }
    [[ "${WATCH_TOKEN:-}" =~ ^[a-f0-9]{64}$ ]] || { echo "WATCH_TOKEN must be 64 lowercase hex characters" >&2; exit 2; }
    name="doom-play-$target"
    if [ "$target" = "$player" ]; then svc=doom; else svc=$(svc_of "$target"); fi
    cmd="/usr/local/bin/play-client.sh, \"$svc\", \"10666\", \"$player\""
    port=17777; pull=Never; cpu=400m; mem=384Mi ;;   # 400m: the player's quota (1000m) also holds the robot and the probe
  bot)
    pat="${3:?robot a, b, c or d}"; [[ "$pat" =~ ^[abcd]$ ]] || { echo "a bot is a, b, c or d" >&2; exit 2; }
    brain="${4:-reflex}"; skill=""; case "$brain" in tactical:*|team:*|detector:*|strategist:*) skill=${brain#*:}; brain=${brain%%:*} ;; esac   # tactical:easy (#190)
    [[ "$brain" =~ ^(pattern|random|reflex|tactical|team|detector|strategist)$ ]] || { echo "a bot's brain is pattern, random, reflex, tactical, team, detector or strategist" >&2; exit 2; }   # #121
    [[ "$skill" =~ ^(easy|normal|hard)?$ ]] || { echo "a bot's difficulty is easy, normal or hard" >&2; exit 2; }; [ "$skill" != hard ] || skill=""
    side="${5:-}"; [[ "$side" =~ ^(blue|red)?$ ]] || { echo "a bot's side is blue or red" >&2; exit 2; }   # #133
    name="doom-bot-$pat"; cmd="/bin/sh, -c, \"while :; do ${side:+TEAM=$side }${skill:+SKILL=$skill }BRAIN=$brain PATTERN=$pat CONNECT_WAIT=40 client.sh doom 10666 600 robot-$pat; sleep 5; done\""
    port=; pull=Never; cpu=400m; mem=384Mi ;;
  agent)
    target="${3:?server owner}"; player="${4:?name in the game}"
    [[ "$target" =~ ^[a-z][a-z0-9-]{1,19}$ && "$player" =~ ^[a-z][a-z0-9-]{1,19}$ ]] || { echo "invalid player name" >&2; exit 2; }
    if [ "$target" = "$player" ]; then svc=doom; else svc=$(svc_of "$target"); fi
    name=doom-agent; cmd="/bin/sh, -c, \"while :; do SEAT=1 BRAIN=tactical SKILL=${SKILL:-normal} CONNECT_WAIT=40 client.sh $svc 10666 3600 $player; sleep 5; done\""
    [[ "${SKILL:-normal}" =~ ^(easy|normal|hard)$ ]] || { echo "SKILL is easy, normal or hard" >&2; exit 2; }
    port=; pull=Never; cpu=400m; mem=384Mi ;;
  probe) name=doom-probe cmd="/agnhost, netexec, --udp-port=10666, --http-port=8080" port=10666 pull=IfNotPresent cpu=200m mem=128Mi ;;   # a public image, pulled as poc-party's
  *) echo "usage: pod.sh server|client|watcher|player|bot|agent|probe <image> [target] [watcher|player] [follow] [view]" >&2; exit 2 ;;
esac
img="${2:?image}"
# a person's player (from the browser, or their agent's): when its pod is deleted, by whoever, the kubelet runs preStop first and the game leaves by itself.
# Killed outright, the server keeps the player for another half a minute or more, and one who comes back meanwhile is called <name>2 (#148, #219)
leave=; [ "$1" != player ] && [ "$1" != agent ] || leave=1
# #138: a strategist's pod may reach the house's gateway, with the robot's own key; without one it starts all the same, and plays with its reflexes
plans=; [ "$1" != bot ] || [ "$brain" != strategist ] || plans=1
printf 'apiVersion: v1\nkind: Pod\nmetadata: {name: %s, labels: {app: %s%s}}\nspec:\n  automountServiceAccountToken: false\n' "$name" "$name" "${plans:+, edge-mesh/llm: \"yes\"}"
[ -z "$leave" ] || printf '  terminationGracePeriodSeconds: 5\n'
printf '  securityContext: {runAsNonRoot: true, runAsUser: 65534, seccompProfile: {type: RuntimeDefault}}\n  containers:\n'
printf '  - name: c\n    image: %s\n    imagePullPolicy: %s\n    command: [%s]\n' "$img" "$pull" "$cmd"
[ -z "$port" ] || { if [ "$port" = 17777 ]; then printf '    ports: [{containerPort: %s, protocol: TCP}]\n' "$port"; else printf '    ports: [{containerPort: %s, protocol: UDP}]\n' "$port"; fi; }
[ "${1:-}" != watcher ] && [ "${1:-}" != player ] || printf '    env: [{name: WATCH_TOKEN, value: "%s"}]\n' "$WATCH_TOKEN"
[ -z "$plans" ] || for v in URL:url KEY:key; do [ "$v" != URL:url ] || printf '    env:\n'; printf '    - {name: LLM_%s, valueFrom: {secretKeyRef: {name: llm-robot-%s, key: %s, optional: true}}}\n' "${v%:*}" "$pat" "${v#*:}"; done
printf '    resources: {requests: {cpu: 200m, memory: 128Mi}, limits: {cpu: %s, memory: %s, ephemeral-storage: 512Mi}}\n' "$cpu" "$mem"
printf '    securityContext: {allowPrivilegeEscalation: false, capabilities: {drop: [ALL]}}\n'
[ -z "$leave" ] || cat <<'YAML'
    lifecycle: {preStop: {exec: {command: [/bin/sh, -c, 'for c in /proc/[0-9]*/comm; do p=${c#/proc/}; [ "$(cat "$c" 2>/dev/null)" != odamex ] || kill "${p%/comm}"; done; sleep 2']}}}
YAML
