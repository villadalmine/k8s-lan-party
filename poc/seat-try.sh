#!/usr/bin/env bash
# Try an agent's seat on this machine, with no cluster (#210): a game server, a rival robot and your player in containers, the match in the
# browser and the agent in this terminal. Ctrl-C or /quit ends it all. Needs podman or docker, and the game's image (poc/doom/build.sh).
#   OPENROUTER_API_KEY=... poc/seat-try.sh [minutes] [seat_agent.py's options: --model, --key-file, --max-usd]
#   poc/seat-try.sh 20 --manual      you play, with your keys in the browser; no key for a model is needed
#   SEATS=2 poc/seat-try.sh          two more players for other agents (0 to 4): it prints how each connects, a Claude Code session for example
#   RIVAL=easy (or normal, hard)     normal, and easy with --manual
#   RUN=1                            everybody runs, as the game comes; without it they walk, half as fast, and shift runs
set -eu
P=$(cd "$(dirname "$0")" && pwd)      # no cd: a path in the options is the caller's
MIN=20; [[ "${1:-}" =~ ^[0-9]{1,3}$ ]] && { MIN=$1; shift; }
[[ " $* " == *" --manual "* ]] && D=easy || D=normal
RIVAL=${RIVAL:-$D}; [[ "$RIVAL" =~ ^(easy|normal|hard)$ ]] || { echo "RIVAL is easy, normal or hard" >&2; exit 2; }
SEATS=${SEATS:-0}; [[ "$SEATS" =~ ^[0-4]$ ]] || { echo "SEATS is 0 to 4" >&2; exit 2; }
E=$(command -v podman || command -v docker) || { echo "it needs podman or docker" >&2; exit 2; }
I=$("$P/doom/build.sh" --name); TAR=${EMESH_CACHE:-$P/.cache}/doom/$(basename "$I" | tr : -).tar
"$E" image inspect "$I" >/dev/null 2>&1 || [ ! -s "$TAR" ] || "$E" load -q -i "$TAR" >/dev/null     # built before, or by another engine
"$E" image inspect "$I" >/dev/null 2>&1 || { echo "the game's image is not here: build it once with poc/doom/build.sh ($I)" >&2; exit 2; }
N=seat-try; ALL=("$N-rival" "$N-me" "$N-2" "$N-3" "$N-4" "$N-5")     # all of them, always: what a match cut off left holds the server's network
[[ "$("$E" inspect -f '{{.State.Running}}' "$N" 2>/dev/null)" != true ]] || { echo "a match is on already in this machine: end it first" >&2; exit 2; }
OPT=(); NOW=(); [[ "$E" != *podman ]] || { OPT=(--log-driver k8s-file); NOW=(-t 0); }     # podman waits 10 s for each otherwise
clean() { "$E" rm -f "${NOW[@]}" "${ALL[@]}" >/dev/null 2>&1 || true; "$E" rm -f "${NOW[@]}" "$N" >/dev/null 2>&1 || true; }
trap clean EXIT; clean
[[ -n "${RUN:-}" ]] || OPT+=(-e WALK=1)
"$E" run -d --name "$N" "${OPT[@]}" -e GAME=dm -e PLAYERS=6 "$I" server.sh >/dev/null; sleep 2
d=90; player() { d=$((d + 1)); "$E" run -d --name "$1" --network "container:$N" "${OPT[@]}" -e BRAIN=tactical -e DISPLAY_NUM=$d "${@:3}" "$I" client.sh 127.0.0.1 10666 $((MIN * 60)) "$2" >/dev/null; }
player "$N-rival" rival -e "SKILL=$RIVAL"
player "$N-me" agent -e SEAT=1
for ((i = 2; i < SEATS + 2; i++)); do
  player "$N-$i" "player$i" -e SEAT=1
  echo "player$i, for another agent on this machine:  claude mcp add doom-$i -- python3 $P/seat_mcp.py --exec \"$E exec -i $N-$i\""
done
echo "a match of $MIN minutes, the rival $RIVAL; it begins in a few seconds"
for _ in $(seq 40); do "$E" exec "$N-me" test -s /tmp/seat.json 2>/dev/null && break; sleep 1; done
python3 "$P/seat_agent.py" --web --exec "$E exec -i $N-me" "$@"
