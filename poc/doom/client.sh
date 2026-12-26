#!/bin/bash
# The automated player (issue #75 part B): joins an Odamex server, plays for N seconds with its brain (BRAIN, #121: brain.py), quits. A virtual screen (Xvfb) holds the game;
# nothing is shown to anybody. With RECORD=1 the first RECORD_SECONDS of play are also written to /tmp/doom/match.gif (ffmpeg, 320x200).
#   client.sh <host> <port> <seconds> [name]      exit 0 played; 3 no server answered (the party is not open), or it does not have the player any more; 4 other failure
#   client.sh --probe <host> <port>               exit 0 when a UDP "hostname" is answered (poc/doom/pod.sh probe), 3 when not: a party open or closed
# It never reaches anything but the server it is told: no master server, no downloads (the wad is in the image).
if [ "${1:-}" = --probe ]; then   # one datagram on a new local port (a new flow, whatever an old one still has in conntrack), one answer or none in 3 s
  exec 3<>"/dev/udp/${2:?host}/${3:?port}" && printf hostname >&3 && [ "$(timeout 3 dd bs=64 count=1 <&3 2>/dev/null | wc -c)" -gt 0 ] && exit 0
  exit 3
fi
HOSTNAME_ARG="${1:?host}"; PORT="${2:?port}"; SECS="${3:?seconds}"; NAME="${4:-player}"
PLAN_KEY="${LLM_KEY:-}"; unset LLM_KEY   # #138, bench.py: for plan.py alone, not in the game's environment
OUT="${OUT:-/tmp/doom}"; WAIT="${CONNECT_WAIT:-20}"; REC="${RECORD:-0}"; RECSECS="${RECORD_SECONDS:-24}"
export DISPLAY=":${DISPLAY_NUM:-99}" SDL_AUDIODRIVER=dummy HOME=/tmp   # another number when clients share a network (doom/bench.py)
mkdir -p "$OUT"; rm -rf "${OUT:?}"/* /tmp/where.json /tmp/order /tmp/seat.json /tmp/shots /tmp/manual /tmp/lease.json /tmp/.odamex/odamex.log   # the game's log is appended to: an old session's lines would look like this one's
IP=$(getent ahostsv4 "$HOSTNAME_ARG" 2>/dev/null | awk '{print $1; exit}'); [ -n "$IP" ] || IP="$HOSTNAME_ARG"
echo "client $NAME: connecting to $HOSTNAME_ARG:$PORT"
mkdir -p "$OUT/fb"   # #188: Xvfb keeps its picture in a file there, read by the brain as it is now
Xvfb "$DISPLAY" -screen 0 320x200x24 -fbdir "$OUT/fb" -nolisten tcp >"$OUT/xvfb.log" 2>&1 & XVFB=$!
sleep 2
cd /opt/odamex || exit 4
# +vid_maxfps 35 (Doom's own tic rate, and Odamex's floor): at Odamex's default of 60 frames a second, drawn for nobody, a spectator
# used its whole 300m limit (DM29); docs/CAPACITY.md has the numbers with the cap (#143). Every reader of it takes 12 or fewer a second.
# TEAM=blue|red (#133, a team match): its side; teammates drawn in magenta and foes in the default green (each player's own choice in
# Odamex, what brain.py tells apart), and the robot's calls on the team chat, a key each (brain.py: CALLS)
# with no teams every foe is drawn in magenta (#188), a colour nothing on the map has: green is the medikits' and armours' too
TEAMARGS=(+r_forceenemycolor 1 +r_enemycolor "ff 00 ff")
case "${TEAM:-}" in
  "") [ "${BRAIN:-}" != detector ] || TEAMARGS=() ;;   # #134: the detector needs no colour: it sees the players as a person does
  blue|red) TEAMARGS=(+cl_team "$TEAM" +r_forceteamcolor 1 +r_teamcolor "ff 00 ff" +r_forceenemycolor 1 +r_enemycolor "40 cf 00"
                      +bind f9 "say_team enemy here" +bind f10 "say_team need help") ;;
  *) echo "client $NAME: TEAM is blue or red" >&2; exit 4 ;;
esac
# idmypos (#177): Odamex's own readout of where its player stands and faces, an option any player can turn on; brain.py reads it in the
# game's log. show_messages 0 keeps it (and every notice) off the robot's screen, which its brain looks at; the log has them all.
PACE=(); [ -z "${WALK:-}" ] || PACE=(+cl_run 0)     # WALK=1: the game's "always run" off, half the speed (shift runs)
./odamex -iwad /opt/wad/freedm.wad -waddir /opt/wad -width 320 -height 200 +vid_maxfps 35 "${PACE[@]}" +cl_name "$NAME" +bind f8 join "${TEAMARGS[@]}" +idmypos 1 +show_messages 0 -connect "$IP:$PORT" >"$OUT/client.out" 2>&1 & GAME=$!
LOG=/tmp/.odamex/odamex.log
key() { xdotool keydown "$1"; sleep 0.25; xdotool keyup "$1"; sleep 0.25; }   # a press shorter than a frame is lost
cleanup() {
  kill "$GAME" "$XVFB" 2>/dev/null
  local n=0; while kill -0 "$GAME" 2>/dev/null && [ "$n" -lt 10 ]; do sleep 0.5; n=$((n + 1)); done   # a game may never handle a TERM (SDL makes it a quit event)
  kill -KILL "$GAME" "$XVFB" 2>/dev/null; wait 2>/dev/null
  rm -f /tmp/where.json /tmp/seat.json /tmp/order /tmp/manual /tmp/lease.json; }
t=0
until grep -q 'Requesting server state' "$LOG" 2>/dev/null && grep -q '^MAP[0-9][0-9]:' "$LOG" 2>/dev/null; do
  sleep 1; t=$((t + 1))
  if [ "$t" -ge "$WAIT" ]; then echo "client $NAME: no server answered at $HOSTNAME_ARG:$PORT in ${WAIT} s"; cleanup; exit 3; fi
done
sed -n 's/^> Hostname: /client '"$NAME"': server: /p; s/^MAP\([0-9][0-9]\): /client '"$NAME"': map MAP\1 /p' "$LOG" | head -2
sleep 1
# leave spectator mode: F8 is bound to `join`, pressed until the server says this player joined (a second press changes nothing). Typed once
# into the console, a lost key left a robot watching its whole session
t=0
until SHOWN=$(joined.py "$NAME" "$LOG"); do
  if [ "$t" -ge 15 ]; then echo "client $NAME: connected, but the server did not let it into the game"; cleanup; exit 3; fi
  key F8; sleep 1; t=$((t + 1))
done
echo "client $NAME: in the game, playing ${SECS} s"
if [ "$REC" = 1 ]; then   # RECORD_AFTER seconds into the game, RECORD_SECONDS of the screen (a late start catches the others who joined)
  ( sleep "${RECORD_AFTER:-0}"; exec ffmpeg -loglevel error -y -draw_mouse 0 -f x11grab -framerate 6 -video_size 320x200 -t "$RECSECS" -i "$DISPLAY" \
    -vf "split[a][b];[a]palettegen=max_colors=40:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4" "$OUT/match.gif" 2>"$OUT/ffmpeg.log" ) & REC_PID=$!
fi
# the robot's brain (#121, brain.py): BRAIN=pattern (the default: fixed patterns a, b, c, one per PATTERN), random, or reflex (it looks at
# its own screen); it prints one line of what it did
# strategist (#138): the tactical brain with a seat, and beside it plan.py, which asks a language model for orders
PLAN_PID=; [ "${BRAIN:-}" != strategist ] || { BRAIN=tactical; SEAT=1; LLM_KEY="$PLAN_KEY" python3 /usr/local/bin/plan.py >"$OUT/plan.out" 2>&1 & PLAN_PID=$!; }
python3 /usr/local/bin/brain.py --profile "${BRAIN:-pattern}" --pattern "${PATTERN:-a}" --name "$SHOWN" --team "${TEAM:-}" --skill "${SKILL:-hard}" ${SEAT:+--seat} --display "$DISPLAY" --screen-file "$OUT/fb/Xvfb_screen0" --seconds "$SECS" >"$OUT/brain.out" & BRAIN_PID=$!
# #207: a server replaced by a new one (it hung, or a new version) does not have this client any more, and the game does not notice
joined.py --gone "$OUT/gone" "$IP" "$PORT" "$NAME" "$LOG" >/dev/null 2>&1 & ASK_PID=$!
wait -n "$BRAIN_PID" "$ASK_PID" 2>/dev/null
if [ -e "$OUT/gone" ]; then
  echo "client $NAME: the server does not have it in the game any more (a new match?)"
  kill "$BRAIN_PID" ${REC_PID:+"$REC_PID"} ${PLAN_PID:+"$PLAN_PID"} 2>/dev/null; cleanup; exit 3
fi
wait "$BRAIN_PID"; kill "$ASK_PID" 2>/dev/null
echo "client $NAME: $(cat "$OUT/brain.out")"
[ -z "$PLAN_PID" ] || { kill "$PLAN_PID" 2>/dev/null; wait "$PLAN_PID" 2>/dev/null; echo "client $NAME: $(cat "$OUT/plan.out")"; }
[ -z "${REC_PID:-}" ] || wait "$REC_PID"
key grave; xdotool type --delay 100 "quit"; sleep 0.3; key Return
t=0; while kill -0 "$GAME" 2>/dev/null && [ "$t" -lt 10 ]; do sleep 1; t=$((t + 1)); done
echo "client $NAME: left the game after ${SECS} s"
cleanup
[ "$REC" != 1 ] || { [ -s "$OUT/match.gif" ] && echo "client $NAME: match.gif $(wc -c <"$OUT/match.gif") bytes"; }
exit 0
