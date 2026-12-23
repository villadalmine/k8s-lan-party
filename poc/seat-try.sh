#!/usr/bin/env bash
# Try an agent's seat on this machine, with no cluster (#210): a game server, a rival robot and your player in containers, the match in the
# browser and the agent in this terminal. Ctrl-C or /quit ends it all. Needs podman or docker, and the game's image (poc/doom/build.sh).
#   OPENROUTER_API_KEY=... poc/seat-try.sh [minutes] [seat_agent.py's options: --model, --key-file, --max-usd]
#   RIVAL=tactical:easy (or normal, hard, the default is normal)
set -eu
cd "$(dirname "$0")"
MIN=20; [[ "${1:-}" =~ ^[0-9]{1,3}$ ]] && { MIN=$1; shift; }
RIVAL=${RIVAL:-tactical:normal}; [[ "$RIVAL" =~ ^tactical:(easy|normal|hard)$ ]] || { echo "RIVAL is tactical:easy, tactical:normal or tactical:hard" >&2; exit 2; }
E=$(command -v podman || command -v docker) || { echo "it needs podman or docker" >&2; exit 2; }
I=$(./doom/build.sh --name)
"$E" image inspect "$I" >/dev/null 2>&1 || { echo "the game's image is not here: build it once with poc/doom/build.sh ($I)" >&2; exit 2; }
N=seat-try-$$; LOG=(); [[ "$E" != *podman ]] || LOG=(--log-driver k8s-file)
NOW=(); [[ "$E" != *podman ]] || NOW=(-t 0)     # podman waits 10 s for each otherwise
trap '"$E" rm -f "${NOW[@]}" "$N-rival" "$N-me" >/dev/null 2>&1; "$E" rm -f "${NOW[@]}" "$N" >/dev/null 2>&1 || true' EXIT
"$E" run -d --name "$N" "${LOG[@]}" -e GAME=dm "$I" server.sh >/dev/null; sleep 2
"$E" run -d --name "$N-rival" --network "container:$N" "${LOG[@]}" -e BRAIN=tactical -e "SKILL=${RIVAL#*:}" -e DISPLAY_NUM=91 "$I" client.sh 127.0.0.1 10666 $((MIN * 60)) rival >/dev/null
"$E" run -d --name "$N-me" --network "container:$N" "${LOG[@]}" -e BRAIN=tactical -e SEAT=1 -e DISPLAY_NUM=92 "$I" client.sh 127.0.0.1 10666 $((MIN * 60)) agent >/dev/null
echo "a match of $MIN minutes against $RIVAL; it begins in a few seconds"
for _ in $(seq 40); do "$E" exec "$N-me" test -s /tmp/seat.json 2>/dev/null && break; sleep 1; done
python3 seat_agent.py --web --exec "$E exec -i $N-me" "$@"
