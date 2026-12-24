#!/bin/sh
# The match's server (issue #75 part B): Odamex with FreeDM (a small deathmatch map: MAP15, 8 starts), deathmatch (sv_gametype 1, GM_DM in Odamex's doomstat.h) no monsters, on 10666/UDP. It is NOT announced to the public master servers
# (sv_usemasters 0: the demo's address stays between the two friends). Its log goes to the pod's log and to /tmp/server.log, where the player
# who runs it reads it with `kubectl exec` (a player's kubeconfig can exec into their own pods, not read pod logs of another namespace).
# Issue #80, so the scripted robots score frags in the recording (Odamex 12.3.0 common/c_cvarlist.cpp and p_user.cpp, read in its source): they
# fire without pause and pick up little (a clip, a shotgun now and then), so their 50 bullets were gone before the recording started (fists only, AMMO 0 in the first run of
# this change): sv_infiniteammo 1 keeps the pistol firing (sv_doubleammo only doubles pickups), and sv_weapondamage 3 makes each hit three times
# stronger, so the few that land kill; a dead robot never presses Use, the only way to respawn, so sv_forcerespawn 1 with sv_forcerespawntime 3 brings it
# back after 3 s. Frags are still never a PASS condition.
# #120: spectators count as clients (sv_maxclients, 4 by default in server/src/sv_cvarlist.cpp), not as players: the house's two robots and
# a spectator for each filled it and a player who accepted the house got "server full" (poc-doom DM36). 8 clients: 4 players (sv_maxplayers)
# and up to 4 spectators (the live page's views).
# #148: the host's console into the running server, a named pipe (Odamex 12.3.0 -confile, common/m_consolecommandstream.cpp: a fifo is
# opened again after each writer, so it is a live console). Only who can exec into this pod writes to it: the host, never a player.
# #133: GAME=team: team deathmatch (sv_gametype 2, GM_TEAMDM), blue against red, friendly fire on (a robot that spares its teammates does so
# by itself, not because the server forgives it), room for two people beside four robots, and a spectator each. A client that names no team is blue
case "${GAME:-dm}" in
  dm) TYPE=1 PLAYERS=${PLAYERS:-4} CLIENTS=8 ;;      # PLAYERS: a match on one machine with more seats (#210, seat-try.sh)
  team) TYPE=2 PLAYERS=6 CLIENTS=12 ;;
  *) echo "server: GAME is dm or team" >&2; exit 2 ;;
esac
# sv_motd (#191): the server's welcome, right after it announces a client: joined.py finds a client's own name by it, so it is set here and
# not left to the default. Changing it on the live console leaves every robot thinking it never got in
cd /opt/odamex || exit 1
rm -f /tmp/console && mkfifo -m 600 /tmp/console || exit 1
exec ./odasrv -confile /tmp/console -iwad /opt/wad/freedm.wad -waddir /opt/wad -port 10666 +sv_usemasters 0 +sv_maxplayers $PLAYERS +sv_maxclients $CLIENTS \
  +sv_hostname "k8s-lan-party doom" +sv_motd "Welcome to Odamex" +sv_gametype $TYPE +sv_friendlyfire 1 +sv_nomonsters 1 +sv_warmup 0 \
  +sv_infiniteammo 1 +sv_weapondamage 3 +sv_forcerespawn 1 +sv_forcerespawntime 3 +map MAP15 2>&1 | tee /tmp/server.log
