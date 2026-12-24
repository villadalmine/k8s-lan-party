#!/usr/bin/env bash
# A player's own game client (issue #102): Odamex on this pod's virtual screen, joined to the game as a player, played from the player's
# browser tab. The tab sees the screen and sends keys through the player's daemon, on the player's own node, to this pod's IP behind the
# per-pod secret (D7, WB08); the keys go to this pod's display :99 only (WB07). Pinned to the player's own node by private admission.
#   play-client.sh <server host> <port> <player>
set -eu
HOST="${1:?server host}"; PORT="${2:?server port}"; NAME="${3:?player name}"
# a player's own game, another player's, or the house match (docs/LIVE-PAGE.md: a player plays it from their own node)
case "$HOST" in doom|doom.play-*.svc.cluster.local|doom.house.svc.cluster.local) ;; *) echo "play client needs an in-cluster Doom service" >&2; exit 2 ;; esac
case "$PORT" in 10666) ;; *) echo "play client only supports the consented Odamex port" >&2; exit 2 ;; esac
[[ "$NAME" =~ ^[a-z][a-z0-9-]{1,19}$ ]] || { echo "invalid Doom player name" >&2; exit 2; }
[[ "${WATCH_TOKEN:-}" =~ ^[a-f0-9]{64}$ ]] || { echo "token missing or invalid" >&2; exit 2; }
export DISPLAY=:99 SDL_AUDIODRIVER=dummy HOME=/tmp
mkdir -p /tmp/doom
rm -f /tmp/doom/* /tmp/.odamex/odamex.log
Xvfb :99 -screen 0 320x200x24 -nolisten tcp >/tmp/doom/xvfb.log 2>&1 & XVFB=$!
sleep 2
IP=$(getent ahostsv4 "$HOST" 2>/dev/null | awk '{print $1; exit}'); [ -n "$IP" ] || IP="$HOST"
cd /opt/odamex
# +vid_maxfps 35 (Doom's own tic rate, and Odamex's floor): at Odamex's default of 60 frames a second, drawn for nobody, a spectator
# used its whole 300m limit (DM29); docs/CAPACITY.md has the numbers with the cap (#143). Every reader of it takes 12 or fewer a second.
# #201: two keys of the tab greet a robot of the house on the game's chat, in words fixed here: a tab still types no text of its own
HELLO=(+bind 8 "say robot-a, how is it going?" +bind 9 "say robot-b, how is it going?")
./odamex -iwad /opt/wad/freedm.wad -waddir /opt/wad -width 320 -height 200 +vid_maxfps 35 +cl_name "$NAME" +bind f8 join "${HELLO[@]}" -connect "$IP:$PORT" >/tmp/doom/client.out 2>&1 & GAME=$!
STREAM= JOIN= ASK=
cleanup() { [ -z "$ASK" ] || kill "$ASK" 2>/dev/null || true; [ -z "$STREAM" ] || kill "$STREAM" 2>/dev/null || true; [ -z "$JOIN" ] || kill "$JOIN" 2>/dev/null || true;
  kill "$GAME" "$XVFB" 2>/dev/null || true
  local n=0; while kill -0 "$GAME" 2>/dev/null && [ "$n" -lt 10 ]; do sleep 0.5; n=$((n + 1)); done   # a game may never handle a TERM (SDL makes it a quit event)
  kill -KILL "$GAME" "$XVFB" 2>/dev/null || true; wait 2>/dev/null || true; }
trap cleanup EXIT INT TERM
t=0
until grep -q 'Requesting server state' /tmp/.odamex/odamex.log 2>/dev/null && grep -q '^MAP[0-9][0-9]:' /tmp/.odamex/odamex.log 2>/dev/null; do
  kill -0 "$GAME" 2>/dev/null || { echo "Odamex exited before connecting" >&2; exit 1; }
  sleep 1; t=$((t + 1)); [ "$t" -lt "${CONNECT_WAIT:-40}" ] || { echo "the game did not answer in ${CONNECT_WAIT:-40}s" >&2; exit 1; }
done
# a new client is a spectator: `join`, bound to F8 as in client.sh, makes it a player; pressed until the server says so. Not in (a full game):
# the player watches. Only this script presses it: the tab's keys never include F8, the console key or Enter (watch_stream.py KEYS).
key() { xdotool keydown "$1"; sleep 0.25; xdotool keyup "$1"; sleep 0.25; }
sleep 1
( t=0   # beside the stream: the tab shows the game at once; a press that failed is pressed again
  until joined.py "$NAME" >/dev/null; do
    kill -0 "$GAME" 2>/dev/null || exit 0
    if [ "$t" -ge 15 ]; then echo "play client $NAME: the server did not let it into the game (full?): it watches"; exit 0; fi
    key F8 || true; sleep 1; t=$((t + 1))
  done
  echo "play client $NAME: joined the game" ) & JOIN=$!
PLAY_INPUT=1 WATCH_FPS="${PLAY_FPS:-10}" python3 /usr/local/bin/watch_stream.py & STREAM=$!
echo "play client $NAME: connected; frames and keys on pod port 17777"
# #207: a new match at the same address does not have this player, and the game does not notice: ended here, the pod starts it again, and it joins
joined.py --gone /tmp/doom/gone "$IP" "$PORT" "$NAME" >/dev/null 2>&1 & ASK=$!
while kill -0 "$GAME" 2>/dev/null && kill -0 "$STREAM" 2>/dev/null && [ ! -e /tmp/doom/gone ]; do sleep 2; done
if [ -e /tmp/doom/gone ]; then echo "play client $NAME: the server does not have it any more (a new match?): starting again"
else echo "play client $NAME: the game or the stream exited"; fi
exit 1
