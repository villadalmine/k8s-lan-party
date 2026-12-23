#!/usr/bin/env bash
# talk-bench.sh (#142): how fast a machine gives the robots their lines, and which lines. One command per machine, no game needed:
#   LLAMA=/path/to/llama-server poc/talk-bench.sh <model.gguf> [<device>|cpu] [threads]
# <device>: a name from `llama-server --list-devices` (default: the first one); cpu: no GPU, with [threads] (default 8).
# It starts llama.cpp's server on 127.0.0.1 for the run, asks the made-up events of `mesh host talk try` (one round to warm it, two that
# count), prints one line and the table's row, and stops the server. Every line said is in the JSON file it names: read them, a fast wrong line is wrong.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
[ $# -ge 1 ] || { sed -n '2,7s/^# \{0,1\}//p' "$0"; exit 2; }
MODEL=$1 DEVICE=${2:-} THREADS=${3:-8} LLAMA=${LLAMA:-llama-server} PORT=${PORT:-8795} WAIT=${WAIT:-90}
[ -f "$MODEL" ] || { echo "talk-bench: no model file $MODEL" >&2; exit 2; }
command -v "$LLAMA" >/dev/null || { echo "talk-bench: no llama-server: LLAMA=/path/to/llama-server" >&2; exit 2; }
if curl -s -m 2 -o /dev/null "http://127.0.0.1:$PORT/health"; then echo "talk-bench: port $PORT is taken: PORT=<another>" >&2; exit 2; fi
OUT=${OUT:-$(mktemp -d)}; mkdir -p "$OUT/state"
opts=(-ngl 99)
if [ "$DEVICE" = cpu ]; then opts=(--device none -ngl 0 -t "$THREADS"); elif [ -n "$DEVICE" ]; then opts+=(--device "$DEVICE"); fi
"$LLAMA" -m "$MODEL" "${opts[@]}" --host 127.0.0.1 --port "$PORT" -c 4096 -np 1 --jinja --reasoning-budget 0 \
  --chat-template-kwargs '{"enable_thinking":false}' >"$OUT/server.log" 2>&1 &
SERVER=$!
trap 'kill "$SERVER" 2>/dev/null; wait "$SERVER" 2>/dev/null || true' EXIT
for ((i = 0; i < WAIT; i++)); do
  if curl -s -m 2 "http://127.0.0.1:$PORT/health" | grep -q '"ok"'; then break; fi
  kill -0 "$SERVER" 2>/dev/null || { tail -5 "$OUT/server.log" >&2; echo "talk-bench: the server stopped" >&2; exit 1; }
  sleep 1
done
((i < WAIT)) || { echo "talk-bench: the server is not ready after $WAIT s: WAIT=<seconds>" >&2; exit 1; }
talk() { python3 "$HERE/talk.py" "$@" --state "$OUT/state"; }
talk on --url "http://127.0.0.1:$PORT/v1" --model bench >/dev/null
talk try --runs 1 >/dev/null
talk try --runs 2 >"$OUT/lines.json"
python3 - "$OUT/lines.json" "$(basename "$MODEL")" "${DEVICE:-first device}" <<'P'
import json, sys
r = json.load(open(sys.argv[1]))
print(f"{sys.argv[2]} on {sys.argv[3]}: {r['tries']} lines, median {r['median_seconds']} s, longest {r['longest_seconds']} s, {r['how']}")
print(f"| {sys.argv[2]}, {sys.argv[3]} | {r['median_seconds']} s | {r['longest_seconds']} s | {r['how'].get('ok', 0)} of {r['tries']} |")
P
echo "the lines: $OUT/lines.json"
