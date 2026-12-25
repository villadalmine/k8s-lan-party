#!/usr/bin/env bash
# One read-only Odamex spectator, pinned by participant admission to the watcher's own node.
# Its JPEG endpoint is authenticated and reached by that node's local daemon through this pod's IP.
set -eu
HOST="${1:?server host}"; PORT="${2:?server port}"; TARGET="${3:?player to follow}"; WATCHER="${4:?watcher name}"
NAME="${WATCH_NAME:-watch-$WATCHER}"
# a player's game, or the house match (docs/LIVE-PAGE.md): its spectators doom-watch-house and doom-watch-house-b read doom.house
case "$HOST" in doom.play-*.svc.cluster.local|doom.house.svc.cluster.local) ;; *) echo "watch client needs an in-cluster Doom service" >&2; exit 2 ;; esac
case "$PORT" in 10666) ;; *) echo "watch client only supports the consented Odamex port" >&2; exit 2 ;; esac
[[ "$TARGET" =~ ^[a-z][a-z0-9-]{1,19}$ && "$WATCHER" =~ ^[a-z][a-z0-9-]{1,19}$ && "$NAME" =~ ^[a-z][a-z0-9-]{1,29}$ ]] || { echo "invalid Doom player name" >&2; exit 2; }
[[ "${WATCH_TOKEN:-}" =~ ^[a-f0-9]{64}$ ]] || { echo "watch token missing or invalid" >&2; exit 2; }
export DISPLAY=:99 SDL_AUDIODRIVER=dummy HOME="${WATCH_HOME:-/tmp}"   # Odamex keeps its log under $HOME; the tests point it elsewhere
mkdir -p "$HOME/doom"
rm -f "$HOME"/doom/*
Xvfb :99 -screen 0 320x200x24 -nolisten tcp >"$HOME/doom/xvfb.log" 2>&1 & XVFB=$!
cd "${ODAMEX_DIR:-/opt/odamex}"
LOG="$HOME/.odamex/odamex.log"
GAME= STREAM= PAUSE= ASK=
cleanup() { [ -z "$ASK" ] || kill "$ASK" 2>/dev/null || true; [ -z "$STREAM" ] || kill "$STREAM" 2>/dev/null || true; [ -z "$GAME" ] || stop_game; [ -z "$PAUSE" ] || kill "$PAUSE" 2>/dev/null || true; kill "$XVFB" 2>/dev/null || true; }   # no bare `wait`: run from the TERM trap during another wait, bash spins in it
pause() { sleep "$1" & PAUSE=$!; wait "$PAUSE" || true; PAUSE=; }   # a stop (TERM) interrupts a pause at once, not when the sleep ends
trap cleanup EXIT
trap 'exit 143' INT TERM   # a pod being deleted stops here, even inside the reconnect's retries (cleanup runs on EXIT)
# One Odamex spectator following $TARGET. A newly connected client is a spectator and stays one: nothing types `join`. No keyboard at
# all: `+spy <player>` on the command line sets the name Odamex follows, applied on connecting and on the spectator's own respawn
# (CL_CheckDisplayPlayer, cl_main.cpp of 12.3.0), but not when the followed player leaves and comes back: the house's robots reconnect
# every 10 minutes, and a spectator that followed once stayed for days on a fixed spot (the week demo, 528 reconnects). So when the
# target disconnects and joins again the spectator connects again; the virtual screen and the frame stream stay up (they read the display, not the game).
# Typing in the console with xdotool lost keys and sent the text to chat (`<SPEC> watch-host: ers`, the Dell run of 124c098).
spectate() {
  # #207: the match may be a new one at the same address, which this client does not notice: joined.py asks the server whether it is still in
  [ -z "$ASK" ] || kill "$ASK" 2>/dev/null || true
  rm -f "$HOME/doom/gone"; joined.py --gone "$HOME/doom/gone" "$HOST" "$PORT" "$NAME" "$LOG" >/dev/null 2>&1 & ASK=$!
  rm -f "$LOG"   # the game's log is appended to: an old session's lines would look like this one's
  # +vid_maxfps 35 (Doom's own tic rate, and Odamex's floor): at Odamex's default of 60 frames a second, drawn for nobody, a spectator
  # used its whole 300m limit (DM29); docs/CAPACITY.md has the numbers with the cap (#143). Every reader of it takes 12 or fewer a second.
  ./odamex -iwad /opt/wad/freedm.wad -waddir /opt/wad -width 320 -height 200 +vid_maxfps 35 +cl_name "$NAME" +spy "$TARGET" -connect "$HOST:$PORT" >"$HOME/doom/client.out" 2>&1 & GAME=$!
  local t=0
  until grep -q 'Requesting server state' "$LOG" 2>/dev/null && grep -q '^MAP[0-9][0-9]:' "$LOG" 2>/dev/null; do
    kill -0 "$GAME" 2>/dev/null || { echo "Odamex exited before connecting" >&2; return 1; }
    sleep 1; t=$((t + 1)); [ "$t" -lt "${CONNECT_WAIT:-40}" ] || { echo "spectator did not connect in ${CONNECT_WAIT:-40}s" >&2; return 1; }
  done
  t=0
  until grep -q "$NAME has connected" "$LOG" 2>/dev/null; do   # the server's announcement, as every player sees it
    sleep 1; t=$((t + 1)); [ "$t" -lt 10 ] || { echo "the server did not announce the spectator $NAME" >&2; return 1; }
  done
  t=0
  until grep -q "Following player '$TARGET'" "$LOG" 2>/dev/null; do
    sleep 1; t=$((t + 1)); [ "$t" -lt 10 ] || { echo "Odamex did not accept spectator target" >&2; return 1; }
  done
}
# How many times the target joined the game since this connection began following it: after a disconnect, or for the first time. Odamex
# prints "Following player" as soon as +spy runs, even before the target is in the game, and +spy then follows it when it first joins,
# but not always: at the week demo's upgrade to v0.14 one spectator of two stayed on the fixed spot it connected at, with the same log
# as the other. A connection made with the target in the game follows it, so any join means connecting again (once, a few seconds).
back() { awk -v j="$TARGET joined the game" '/^Following player /{n=0} index($0, j) == 1 {n++} END{print n+0}' "$LOG" 2>/dev/null || echo 0; }
stop_game() {   # SDL turns SIGTERM into a quit event; a game that ignores it gets SIGKILL after 5 s, never a wait without end
  local t=0
  kill "$GAME" 2>/dev/null || return 0
  while kill -0 "$GAME" 2>/dev/null && [ "$t" -lt 10 ]; do sleep 0.5; t=$((t + 1)); done
  kill -KILL "$GAME" 2>/dev/null || true; wait "$GAME" 2>/dev/null || true
}
spectate || exit 1
python3 "${STREAM_PY:-/usr/local/bin/watch_stream.py}" & STREAM=$!
echo "watch client $NAME: following $TARGET; authenticated frame stream on pod port 17777"
while kill -0 "$GAME" 2>/dev/null && kill -0 "$STREAM" 2>/dev/null; do
  pause 2
  if [ -e "$HOME/doom/gone" ]; then echo "watch client $NAME: the server does not have it any more (a new match?); connecting again"
  elif [ "$(back)" -gt 0 ]; then echo "watch client $NAME: $TARGET joined the game; connecting again to follow"
  else continue; fi
  stop_game
  # the server may still hold the old connection under the same name for a while (the week demo: "did not connect in 40s" twice in an
  # hour): try again after a pause before giving up, so the page keeps its frames instead of waiting for the pod's restart backoff
  ok=; for wait_s in "${REJOIN_WAIT:-2}" "${RETRY_WAIT:-10}" "$(( ${RETRY_WAIT:-10} * 2 ))"; do
    pause "$wait_s"
    if spectate; then ok=1; break; fi
    stop_game
  done
  [ -n "$ok" ] || { echo "watch client $NAME: could not follow $TARGET again" >&2; exit 1; }
done
echo "watch client $NAME: spectator or frame stream exited"
exit 1
