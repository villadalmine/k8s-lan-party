#!/usr/bin/env bash
# make poc-doom: the Doom demo over a LAN party, part B of issue #75 (DESIGN.md section 14.3), end to end on Incus VMs. The players carry the names of
# id Software's Doom creators, as a tribute (the game is FreeDM, from the Freedoom project, not id's Doom): romero hosts an Odamex deathmatch
# server on FreeDM MAP15 (10666/UDP); carmack and petersen are his friends. romero's own robot plays from his namespace; carmack's robot joins
# through a party and, while he plays, petersen's robot cannot reach the server (a party between two is nothing to a third); then romero invites
# petersen, she accepts, and she joins: three players. carmack and petersen never open to each other (a party is a pair). The proof is on the
# server: it logs who connected, joined and left, with frags and deaths (not a number of frags: scripted robots may not meet). Without consent,
# with one consent and after `leave` the same client gets no answer. The image has Odamex (GPL) and FreeDM (BSD) and nothing non-free; it is
# built once (poc/doom/build.sh) and loaded into the nodes. carmack's robot records its virtual screen as a GIF (SHOWCASE keeps it).
# Needs a Linux host with Incus. PASS/FAIL per step; identical across runs. CNI=cilium by default (the demo's CNI); CNI=flannel also runs.
# D6 (#101, DM24 on): the host's watcher needs an `own` machine that is not the control plane: hostpc, issued by the host like n1 (never through
# `mesh host invite`, which refuses own), joins after the match.
# POOL_LEASE (default 4500 s) must cover DM03-DM37 (DM38 and DM39 need no lease; romero's lease while the host watches; petersen's while she plays the house match). KEEP=1 leaves the VMs. SHOWCASE=<dir> also writes the player's and the host's screens there.
# UNTIL=DMxx stops after that step and keeps the VMs (poc/doom/week.sh: UNTIL=DM27 leaves a match and the host's spectator running).
# OWN_CERT_DURATION (default 2h): the certificate of the host's own machine hostpc.
set -u
export RUNTIME=incus MAX_VMS=6 CNI="${CNI:-cilium}" TAINT=no   # TAINT pinned as poc-pool (issue #59)
. "$(dirname "$0")/lib.sh"
. "$POC/vm/lib-vm.sh"
"$POC/vm/down.sh" >/dev/null 2>&1
mkdir -p "$STATE"
LOG="$CACHE/poc-doom.log"; : >"$LOG"
MESH="$POC/mesh"
LEASE="${POOL_LEASE:-4500}"
PLAY="${DOOM_SECONDS:-40}"   # how long petersen plays; carmack plays long enough to still be in the game when she has joined
LONG=$((PLAY * 3 + 30))
export POOL_CONFIG="$STATE/pool-test.yaml"
sed -e "s/^lease_seconds: [0-9]*/lease_seconds: $LEASE/" -e "s/^slots: [0-9]*/slots: 3/" -e "s/^idle_kick_seconds: [0-9]*/idle_kick_seconds: 0/" \
  "$POC/pool.yaml" >"$POOL_CONFIG"
ADM="$STATE/admission"; OUTD="$STATE/doom"; mkdir -p "$OUTD"
unset ADMISSION_NOTIFY_CMD ADMISSION_NOTIFY_IP
SC="${SHOWCASE:-}"; SCP="$POC/page/whatsnew/showcase.py"; [ -z "$SC" ] || { mkdir -p "$SC"; : >"$SC/player.raw"; : >"$SC/host.raw"; }
shot() { if [ -n "$SC" ]; then python3 "$SCP" stamp "$SC/$1.raw" "$2"; else cat; fi; }   # shot <player|host> <shown command>: stdin is its output
say() { [ -z "$SC" ] || python3 "$SCP" note "$SC/$1.raw" "$2"; }                         # say <side> <text>: a chapter title of the story
show() { local side="$1" shown="$2"; shift 2; "$@" 2>&1 | shot "$side" "$shown"; return "${PIPESTATUS[0]}"; }
told() { local o; o=$(cat); printf '%s\n' "$o"; [ -z "$SC" ] || printf '%s\n' "$o" | shot "$1" "$2"; }   # told <side> <shown>: stdin to the log, and to that screen   # run; with SHOWCASE it is that screen

ready() { [ "$(k get node "$1" -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}' 2>/dev/null)" = True ]; }
out_has() { local want="$1"; shift; local o; o=$("$@" 2>&1); echo "$o"; echo "$o" | grep -qF -- "$want"; }
tick() { "$MESH" host auto --once; }
P() { incus exec "emesh-$1" -- edge-mesh "${@:2}"; }   # P <player> <edge-mesh arguments...>: the player's own command on their machine
K() { local who="$1"; shift; P "$who" kubectl "$@"; }
pod_of() { if [ "$1" = romero ]; then echo doom-bot; else echo doom-client; fi; }   # each player's robot pod (romero's is beside his server)
SVC=doom.play-romero.svc.cluster.local
PEOPLE="romero carmack petersen"
WATCH_TOKEN= WATCH_IP= WATCH_NAME=doom-watch-romero
shown() { echo "sudo edge-mesh kubectl exec $(pod_of "$1") -- client.sh $SVC 10666 $2 $1"; }   # what the player types (shown on the player's screen)
probe() { K "$1" exec "$(pod_of "$1")" -- client.sh --probe "doom-probe.play-$2.svc.cluster.local" 10666; }   # probe <from> <to's namespace>: UDP 10666, no game, no log line
open_now() { probe "$1" "$2"; }
closed_now() { local rc; probe "$1" "$2"; rc=$?; [ "$rc" -eq 3 ]; }   # exactly 3: no answer; any other failure is not a closed party
open_both() { open_now "$1" "$2" && open_now "$2" "$1"; }
closed_both() { closed_now "$1" "$2" && closed_now "$2" "$1"; }
server_log() { K romero exec doom-server -- cat /tmp/server.log; }
connects() { server_log | grep -c "^\[[0-9:]*\] $1 has connected\."; }   # connections of one player

host_init() { "$MESH" host init && { [ "$CNI" != cilium ] || "$POC/cilium.sh"; }; }
image() { # the image, once (cached by the hash of its inputs), and its name
  local out; out=$("$POC/doom/build.sh") || { echo "$out"; return 1; }
  DOOM_IMG=$(echo "$out" | tail -2 | head -1); TAR=$(echo "$out" | tail -1); echo "$DOOM_IMG $TAR"; [ -s "$TAR" ] && [ -n "$DOOM_IMG" ]; }
admitted() { "$MESH" host request romero --ip 198.51.100.10 && "$MESH" host request carmack --ip 198.51.100.20 && "$MESH" host request petersen --ip 198.51.100.30 &&
  "$MESH" host auto on && say host "three friends ask for a place; one tick of the host admits all three" && out_has "approved 3 | slots 3/3 used" show host "mesh host auto --once" tick; }
joined() { # the three machines first, at once (a VM takes minutes, more on a slow pool), then the three joins: a join token lives 8 minutes
  # from the tick of DM03, and three machines made one after the other outlived petersen's (the regression of 2026-11-26)
  local w pids=""
  for w in $PEOPLE; do vm_new "$w" >"$STATE/vm-$w.log" 2>&1 & pids="$pids $!"; done
  for w in $pids; do wait "$w" || { tail -n 5 "$STATE"/vm-*.log; return 1; }; done
  for w in $PEOPLE; do dx "$w" edge-mesh join /bundle --accept-golden-rule || return 1; done
  for w in $PEOPLE; do wait_for 420 ready "$w" || return 1; done; }
loaded() { # no registry: the tarball goes into each player's node (k3s ctr), which then has the image and pulls nothing
  local who; for who in $PEOPLE; do
    incus file push -q "$TAR" "emesh-$who/root/doom.tar" && incus exec "emesh-$who" -- sh -c 'k3s ctr -n k8s.io images import /root/doom.tar >/dev/null && rm -f /root/doom.tar' &&
    incus exec "emesh-$who" -- sh -c "k3s crictl images 2>/dev/null | grep -q 'emesh-doom'" || return 1; done; }
srv_init() { server_log | grep -q 'Odamex Server Initialized'; }
server_up() { # romero's server and its UDP Service; Ready; the log says the map is loaded and the public master servers are not contacted
  "$POC/doom/pod.sh" server "$DOOM_IMG" | K romero apply -f - && K romero expose pod doom-server --name doom --port 10666 --protocol UDP &&
  K romero wait --for=condition=Ready pod/doom-server --timeout=240s &&
  wait_for 60 srv_init &&
  server_log | grep -q 'Masters will not be contacted because sv_usemasters is 0' && server_log | grep -q 'MAP15' &&
  say player "romero: a Doom deathmatch server (Odamex, FreeDM) in his namespace, on a UDP Service" && show player "sudo edge-mesh kubectl get pods,svc" K romero get pods,svc; }
robots_up() { # a robot pod and a UDP echo (the probe: an open party from a closed one, without joining the game) in every namespace
  local w; "$POC/doom/pod.sh" client "$DOOM_IMG" doom-bot | K romero apply -f - || return 1
  for w in carmack petersen; do "$POC/doom/pod.sh" client "$DOOM_IMG" | K "$w" apply -f - || return 1; done
  for w in $PEOPLE; do "$POC/doom/pod.sh" probe "$AGNHOST_IMAGE" | K "$w" apply -f - && K "$w" expose pod doom-probe --name doom-probe --port 10666 --protocol UDP || return 1; done
  for w in $PEOPLE; do K "$w" wait --for=condition=Ready "pod/$(pod_of "$w")" pod/doom-probe --timeout=240s || return 1; done
  say player "carmack and petersen: a robot pod each in their own namespace (a virtual screen, a recorder, a script that plays); romero's is beside his server"
  show player "sudo edge-mesh kubectl get pods" K carmack get pods; }
nobody() { # <who>'s robot reaches no server (exit 3: nobody answered) and the server log has no new connection of theirs: $2 = how many it may hold
  local o rc; o=$(show player "$(shown "$1" 10)" K "$1" exec "$(pod_of "$1")" -- env CONNECT_WAIT=15 client.sh "$SVC" 10666 10 "$1" 2>&1); rc=$?; echo "$o"; echo "exit $rc"
  [ "$rc" -eq 3 ] && echo "$o" | grep -q 'no server answered' && [ "$(connects "$1")" -eq "$2" ]; }
no_consent() { say player "romero runs the server in his namespace; his friends' robots try it. Nobody has agreed to anything yet"
  closed_now carmack romero && closed_now petersen romero && nobody carmack 0 && nobody petersen 0; }
one_side() { say player "romero invites carmack: his consent alone opens nothing"
  out_has "your consent is recorded" show player "sudo edge-mesh party invite carmack" P romero party invite carmack && tick &&
  out_has "waiting for carmack to accept" show player "sudo edge-mesh party list" P romero party list && closed_now carmack romero && nobody carmack 0 &&
  [ -z "$(k get networkpolicies -A -l edge-mesh/party -o name)" ]; }
open_party() { say player "carmack accepts: now both agreed"; say host "the host's tick: both consents, both namespaces live, so it opens the party"
  out_has "your consent is recorded" show player "sudo edge-mesh party accept romero" P carmack party accept romero &&
  out_has "party: romero -> carmack: active: ports 10666/UDP" show host "mesh host auto --once" tick &&
  out_has "active: ports 10666/UDP" show player "sudo edge-mesh party list" P carmack party list &&
  out_has "active: ports 10666/UDP" show host "mesh host party" "$MESH" host party list && wait_for 90 open_both carmack romero; }
start_match() { # romero's robot plays his own server (no party needed), then carmack's joins through the party and keeps playing; carmack's screen is the GIF
  say player "romero's robot joins his own server first (it is in his namespace: no party needed)"
  incus exec emesh-romero -- edge-mesh kubectl exec doom-bot -- env PATTERN=b CONNECT_WAIT=40 client.sh doom 10666 $((LONG + 60)) romero >"$STATE/romero.out" 2>&1 &
  BOT=$!; wait_for 60 sh -c "grep -q 'in the game' '$STATE/romero.out'" || return 1
  incus exec emesh-carmack -- edge-mesh kubectl exec doom-client -- env PATTERN=a RECORD=1 RECORD_AFTER=75 RECORD_SECONDS=30 CONNECT_WAIT=40 client.sh "$SVC" 10666 "$LONG" carmack >"$STATE/carmack.out" 2>&1 &
  CARM=$!; wait_for 90 sh -c "grep -q 'in the game' '$STATE/carmack.out'" && [ "$(connects carmack)" -eq 1 ]; }
watcher_up() { # D7: one authenticated spectator pod in carmack's namespace, private admission pins it to his own node
  localhost_always || return 1
  WATCH_TOKEN=$(python3 -c 'import secrets; print(secrets.token_hex(32))') || return 1
  WATCH_TOKEN="$WATCH_TOKEN" "$POC/doom/pod.sh" watcher "$DOOM_IMG" romero carmack carmack | K carmack apply -f - || return 1
  K carmack wait --for=condition=Ready "pod/$WATCH_NAME" --timeout=240s || return 1
  local pod; pod=$(K carmack get pod "$WATCH_NAME" -o json) || return 1
  read -r WATCH_IP node hostports < <(python3 -c 'import json,sys; p=json.load(sys.stdin); ports=[x for c in p["spec"]["containers"] for x in c.get("ports",[]) if "hostPort" in x]; print(p["status"].get("podIP", ""), p["spec"].get("nodeName", ""), len(ports))' <<<"$pod")
  echo "watcher pod: ip=$WATCH_IP node=$node hostPorts=$hostports"
  [ -n "$WATCH_IP" ] && [ "$node" = carmack ] && [ "$hostports" = 0 ] || return 1
  # `can-i create pods/portforward` would ask about a POD called portforward (yes: a player creates pods); the subresource is a flag
  local pf; pf=$(P carmack kubectl auth can-i create pods --subresource=portforward 2>&1); echo "carmack can-i create pods --subresource=portforward: $pf"
  [ "$(echo "$pf" | head -1)" = no ] || return 1
  wait_for 90 watcher_running && wait_for 60 watcher_announced || { watcher_why carmack; return 1; }
  # a restarted spectator connects twice (DM20 counts one): say why here, where it happened
  [ "$(K carmack get pod "$WATCH_NAME" -o jsonpath='{.status.containerStatuses[0].restartCount}')" = 0 ] || { watcher_why carmack; return 1; }
  K carmack logs "$WATCH_NAME" | grep -E 'following carmack|PLAYERS IN GAME|watch-carmack'
  server_log | grep 'watch-carmack has connected'
  echo "watch stream pod=$WATCH_NAME node=$node pod-ip=$WATCH_IP port=17777 hostPort=$hostports port-forward=denied"
}
localhost_always() { # Kubernetes' local node-to-pod path is pinned explicitly when the PoC uses Cilium
  [ "$CNI" != cilium ] && return 0
  local pod= conf
  for pod in $(k -n kube-system get pods -l k8s-app=cilium -o name); do
    conf=$(k -n kube-system exec "$pod" -- cilium-dbg config --all) || return 1
    echo "$conf" | grep -qiE 'allow.?localhost[^[:alnum:]]+always' || { echo "Cilium $pod does not report allow-localhost=always"; return 1; }
  done
  [ -n "$pod" ]
}
watcher_why() { # what the spectator saw, when it did not get there: its own output and Odamex's log (no token is in either)
  local who="$1" ns; ns=$([ "$who" = host ] && echo watch-host || echo "play-$who")
  local pod; pod=$([ "$who" = host ] && echo doom-watch-romero || echo "$WATCH_NAME")
  k -n "$ns" get pods -o wide; k -n "$ns" logs "$pod" --tail=40; k -n "$ns" logs "$pod" --previous --tail=40 2>&1 | sed 's/^/previous: /' 
  k -n "$ns" exec "$( [ "$who" = host ] && echo doom-watch-romero || echo "$WATCH_NAME")" -- sh -c 'tail -40 /tmp/.odamex/odamex.log; tail -20 /tmp/doom/client.out' 2>&1 | tail -60
  server_log | tail -15; }
watcher_running() { K carmack logs "$WATCH_NAME" 2>/dev/null | grep -q 'following carmack'; }
watcher_announced() { server_log | grep -q 'watch-carmack has connected'; }
watch_frame() { # token travels over stdin; it never appears in an exec argument or a log line
  local node="$1" token="$2" url="$3"
  printf '%s\n' "$token" | incus exec "emesh-$node" -- python3 -c 'import sys,urllib.request; u=sys.argv[1]; t=sys.stdin.readline().strip(); r=urllib.request.urlopen(urllib.request.Request(u,headers={"Authorization":"Bearer "+t}),timeout=5); sys.stdout.buffer.write(r.read())' "$url"
}
watch_code() { # status only, including connection failure as 000
  local node="$1" token="$2" url="$3"
  if [ -n "$token" ]; then
    printf '%s\n' "$token" | incus exec "emesh-$node" -- python3 -c 'import sys,urllib.request,urllib.error; u=sys.argv[1]; t=sys.stdin.readline().strip(); q=urllib.request.Request(u,headers={"Authorization":"Bearer "+t});
try: print(urllib.request.urlopen(q,timeout=5).status)
except urllib.error.HTTPError as e: print(e.code)
except Exception: print("000")' "$url"
  else
    incus exec "emesh-$node" -- python3 -c 'import sys,urllib.request,urllib.error; u=sys.argv[1];
try: print(urllib.request.urlopen(u,timeout=5).status)
except urllib.error.HTTPError as e: print(e.code)
except Exception: print("000")' "$url"
  fi
}
watcher_local_frames() { # D7: own node succeeds; missing/wrong credentials do not; port-forward is not granted
  local url="http://$WATCH_IP:17777/frame" code wrong tmp="$OUTD/watch.jpg" previous current changed=0
  code=$(watch_code carmack "" "$url") || return 1; [ "$code" = 401 ] || return 1
  wrong=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
  code=$(watch_code carmack "$wrong" "$url"); [ "$code" = 401 ] || return 1
  wait_for 30 watch_frame_available || return 1
  watch_frame carmack "$WATCH_TOKEN" "$url" >"$tmp" || return 1
  python3 - "$tmp" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1]); b=p.read_bytes()
raise SystemExit(0 if b.startswith(b"\xff\xd8") and b.endswith(b"\xff\xd9") and 300 < len(b) < 2_000_000 else 1)
PY
  previous=$(sha256sum "$tmp" | cut -d' ' -f1)
  for _ in 1 2 3 4 5; do
    sleep 1
    watch_frame carmack "$WATCH_TOKEN" "$url" >"$tmp" || return 1
    current=$(sha256sum "$tmp" | cut -d' ' -f1)
    [ "$current" = "$previous" ] || { changed=1; break; }
  done
  [ "$changed" = 1 ] || return 1
  echo "watch stream: unauthenticated=401 wrong-token=401; player-node Pod-IP returned changing JPEG frames ($(wc -c <"$tmp") bytes); port-forward=denied"
}
watch_frame_available() { [ "$(watch_code carmack "$WATCH_TOKEN" "http://$WATCH_IP:17777/frame")" = 200 ]; }
third_out() { # carmack is in the game: petersen's robot still gets nothing (the party is carmack's and romero's), and carmack and petersen do not reach each other
  say player "carmack is playing. petersen's robot tries the same server: carmack's party with romero is nothing to her"
  closed_now petersen romero && nobody petersen 0 && closed_both carmack petersen; }
third_in() { say player "romero invites petersen; petersen accepts"; say host "a second party, romero and petersen: another pair, another policy"
  out_has "your consent is recorded" show player "sudo edge-mesh party invite petersen" P romero party invite petersen &&
  out_has "your consent is recorded" show player "sudo edge-mesh party accept romero" P petersen party accept romero &&
  out_has "party: romero -> petersen: active: ports 10666/UDP" show host "mesh host auto --once" tick &&
  out_has "active: ports 10666/UDP" show host "mesh host party" "$MESH" host party list &&
  wait_for 90 open_both petersen romero && open_both carmack romero && closed_both carmack petersen; }   # carmack and petersen stay closed: a party is a pair
watcher_isolation() { # the exact Pod IP is unreachable from another player's node and pod, despite a party to the game server
  local url="http://$WATCH_IP:17777/frame" node_code pod_code
  node_code=$(watch_code petersen "" "$url") || return 1
  pod_code=$(K petersen exec doom-client -- curl --silent --show-error --output /dev/null --write-out '%{http_code}' --connect-timeout 3 --max-time 5 "$url" 2>/dev/null) || pod_code=000
  [ "$node_code" = 000 ] && [ "$pod_code" = 000 ] || { echo "isolation failed: petersen node=$node_code pod=$pod_code"; return 1; }
  echo "watch stream Pod IP denied from petersen node and petersen namespace pod"
}
play_third() { # petersen's robot joins through her own party and plays in the same match
  local o; o=$(show player "$(shown petersen "$PLAY")" K petersen exec doom-client -- env PATTERN=c CONNECT_WAIT=40 client.sh "$SVC" 10666 "$PLAY" petersen 2>&1); echo "$o"
  echo "$o" | grep -q 'client petersen: map MAP15' && echo "$o" | grep -q 'client petersen: in the game' && echo "$o" | grep -q 'left the game'; }
finish_match() { # the long sessions end; carmack's screen was recorded
  wait "$CARM" "$BOT"; say player "carmack's session (played in the background while the others joined; the robot's own output)"
  show player "$(shown carmack "$LONG")" cat "$STATE/carmack.out" >/dev/null; grep -q 'left the game' "$STATE/carmack.out" && grep -q 'client carmack: map MAP15' "$STATE/carmack.out" || return 1
  K carmack exec doom-client -- cat /tmp/doom/match.gif >"$OUTD/match.gif" && [ "$(head -c 6 "$OUTD/match.gif")" = GIF89a ] && [ "$(wc -c <"$OUTD/match.gif")" -lt 5000000 ] &&
    echo "match.gif: $(wc -c <"$OUTD/match.gif") bytes"; }
server_saw() { # romero's server, not the clients, is the witness: the three connected, joined the game, stayed, left, with their frags and deaths
  local log; log=$(server_log) || return 1
  say host "romero's server is the witness: who connected, joined and left, and when, with frags and deaths"
  show host "kubectl exec -n play-romero doom-server -- grep -E 'Masters|MAP15|connected|joined|disconnected' /tmp/server.log" \
    k exec -n play-romero doom-server -- grep -E 'Masters|MAP15|connected|joined|disconnected' /tmp/server.log >/dev/null
  echo "$log" | grep -E 'has connected|joined the game|disconnected'
  echo "$log" | grep -q 'watch-carmack has connected' || return 1
  python3 - "$log" "$PLAY" <<'PY'
import re, sys
log, play = sys.argv[1], int(sys.argv[2])
def at(pat):
    m = re.search(r"\[(\d\d):(\d\d):(\d\d)\] " + pat, log)
    return m and int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])
ok = True
for who, least in (("romero", 1), ("carmack", 3 * play - 20), ("petersen", play - 5)):
    c, j, d = at(who + r" has connected\."), at(who + r" joined the game\."), at(who + r" disconnected\. \((?:-?\d+) (?:KILLS|FRAGS), \d+ DEATHS\)")
    good = None not in (c, j, d) and c <= j < d and d - j >= least
    print(f"server: {who} joined and stayed {d - j if None not in (c, j, d) else '?'} s")
    ok = ok and good
sys.exit(0 if ok else 1)
PY
}
three_connects() { [ "$(connects romero)" -eq 1 ] && [ "$(connects carmack)" -eq 1 ] && [ "$(connects petersen)" -eq 1 ] &&
  [ "$(server_log | grep -c ' has connected\.')" -eq 4 ] && [ "$(server_log | grep -c '^\[[0-9:]*\] watch-carmack has connected\.')" -eq 1 ]; }
leave_closes() { say player "carmack leaves the party: the same robot, the same server, and nobody answers again; petersen's party stays"
  out_has "left: the host closes the party" show player "sudo edge-mesh party leave" P carmack party leave &&
  out_has "party: romero -> carmack: closed: carmack left the party" show host "mesh host auto --once" tick &&
  closed_both carmack romero && nobody carmack 1 && open_both petersen romero; }   # at once: no waiting, no other port; the same flow
idempotent() { # one pair is left (romero and petersen): its two policies; reconcile changes nothing
  local n; n=$(k get networkpolicies -A -l edge-mesh/party -o name | sort | tr '\n' ' ')
  [ "$n" = "networkpolicy.networking.k8s.io/party-petersen networkpolicy.networking.k8s.io/party-romero " ] &&
  out_has "party: unchanged" show host "mesh host party reconcile" "$MESH" host party reconcile && out_has "party: unchanged" "$MESH" host party reconcile; }
free_only() { # nothing non-free is in the image: FreeDM is the only wad, no doom.wad or doom2.wad anywhere, and both licences are there
  local o; o=$(K romero exec doom-server -- sh -c 'ls /opt/wad; find / -xdev -iname "doom*.wad" -o -iname "plutonia.wad" -o -iname "tnt.wad" -o -iname "freedoom*.wad" 2>/dev/null; ls /opt/licenses'); echo "$o"
  [ "$(echo "$o" | sed -n 1p)" = freedm.wad ] && ! echo "$o" | grep -qi '^/.*\.wad' && echo "$o" | grep -q 'odamex-LICENSE-GPL-2.0' &&
  echo "$o" | grep -q 'freedoom-COPYING-BSD-3-Clause.txt'; }

# D6 (#101): the host's watcher identity, watch-host, on the host's own machine
OWN=hostpc
watch_refused() { # with no own node but the control plane (cp is own; the players are friends), there is nowhere for the watcher to run
  local o rc; o=$("$MESH" host watch init 2>&1); rc=$?; echo "$o"; echo "exit $rc"
  [ "$rc" -eq 3 ] && echo "$o" | grep -q "not the control plane" && [ -z "$(k get namespace watch-host --ignore-not-found -o name)" ]; }
own_joins() { # the host issues its own machine (trust own, persistent CA) and it joins like n1 of poc-up; then the watcher can be made
  local ip="${LH_NEB%.*}.60"
  "$POC/issue.sh" "$OWN" "$ip" own "${OWN_CERT_DURATION:-2h}" && node_guard && vm_new "$OWN" &&
  incus exec "emesh-$OWN" -- edge-mesh join /bundle --accept-golden-rule && wait_for 420 ready "$OWN" &&
  k label node "$OWN" node-restriction.kubernetes.io/trust=own --overwrite >/dev/null || return 1
  say host "the host's own machine joins (trust own, not the control plane): the host can now have a watcher, watch-host"
  out_has "its pods run on: $OWN" show host "mesh host watch init" "$MESH" host watch init || return 1
  # no credential for anyone but the host: no ServiceAccount but the default, no Role, no RoleBinding; restricted; its own quota
  [ "$(k get namespace watch-host -o jsonpath='{.metadata.labels.edge-mesh/watcher}')" = host ] &&
  [ "$(k get namespace watch-host -o jsonpath='{.metadata.labels.pod-security\.kubernetes\.io/enforce}')" = restricted ] &&
  [ -z "$(k get roles,rolebindings -n watch-host -o name)" ] && [ "$(k get serviceaccounts -n watch-host -o name)" = serviceaccount/default ] &&
  [ -n "$(k get resourcequota pool -n watch-host -o name)" ] && out_has "watcher: namespace watch-host" "$MESH" host watch status; }
HK() { k -n watch-host "$@"; }   # the host's own kubectl in its watcher namespace (cluster-admin: the host needs no consent to write there)
host_probe() { HK exec doom-client -- client.sh --probe doom-probe.play-romero.svc.cluster.local 10666; }
host_closed() { local rc; host_probe; rc=$?; [ "$rc" -eq 3 ]; }
host_watch_one_side() { # the host asks romero; one consent opens nothing: a client in watch-host, on hostpc, gets no answer from romero's namespace
  incus file push -q "$TAR" "emesh-$OWN/root/doom.tar" && incus exec "emesh-$OWN" -- sh -c 'k3s ctr -n k8s.io images import /root/doom.tar >/dev/null && rm -f /root/doom.tar' || return 1
  "$POC/doom/pod.sh" client "$DOOM_IMG" | HK apply -f - && HK wait --for=condition=Ready pod/doom-client --timeout=240s || return 1
  [ "$(HK get pod doom-client -o jsonpath='{.spec.nodeName}')" = "$OWN" ] || { echo "the watcher's pod is not on $OWN"; return 1; }
  say host "the host asks romero to let it watch: its half of a party, like any player's invite"
  out_has "the party opens when romero runs" show host "mesh host watch invite romero" "$MESH" host watch invite romero &&
  out_has "waiting for romero to accept" "$MESH" host watch status && host_closed &&
  [ -z "$(k get networkpolicies -n watch-host -l edge-mesh/party -o name)" ]; }
host_following() { HK logs doom-watch-romero 2>/dev/null | grep -q 'following romero'; }
host_announced() { server_log | grep -q 'watch-host has connected'; }
host_watch_open() { # romero accepts watch-host; the tick opens it; the host's spectator, on hostpc, follows romero's robot back in the game and is announced
  say player "romero accepts the host as a spectator of his server: the same consent as a player's"
  out_has "your consent is recorded" show player "sudo edge-mesh party accept watch-host" P romero party accept watch-host &&
  out_has "party: romero -> watch-host: active: ports 10666/UDP" show host "mesh host auto --once" tick &&
  wait_for 90 host_probe || return 1
  # the match of DM11-DM18 is over: romero's robot plays again, so there is somebody to follow
  incus exec emesh-romero -- edge-mesh kubectl exec doom-bot -- env PATTERN=b CONNECT_WAIT=40 client.sh doom 10666 120 romero >"$STATE/romero2.out" 2>&1 &
  BOT2=$!; wait_for 60 sh -c "grep -q 'in the game' '$STATE/romero2.out'" || return 1
  [ "$("$POC/doom/build.sh" --name)" = "$DOOM_IMG" ] || { echo "build.sh --name is not the image this run built"; return 1; }
  out_has "watcher: spectator of romero's game, following romero" show host "mesh host watch start romero" "$MESH" host watch start romero &&
  HK wait --for=condition=Ready pod/doom-watch-romero --timeout=240s || return 1
  local node; node=$(HK get pod doom-watch-romero -o jsonpath='{.spec.nodeName}'); echo "host spectator on $node"
  [ "$node" = "$OWN" ] && wait_for 90 host_following && wait_for 60 host_announced || { watcher_why host; return 1; }
  say host "romero's server names the host's spectator: nobody is watched without a line saying who came in"
  show host "kubectl exec -n play-romero doom-server -- grep 'watch-host has connected' /tmp/server.log" \
    k exec -n play-romero doom-server -- grep 'watch-host has connected' /tmp/server.log && host_views; }
host_views() { # the host console's reads: GET /watch (status --json --read-only) and GET /watch/romero/frame (frame), the same engine calls
  local st; st=$("$MESH" host watch status --json --read-only) || return 1; echo "$st"
  echo "$st" | python3 -c 'import json,sys; d=json.load(sys.stdin); s=d["spectators"]; o=sys.argv[1]
ok = d["watcher"] and any(p["owner"]=="romero" and p["status"].startswith("active") for p in d["parties"]) and [(x["owner"], x["node"], x["following"], x["ready"]) for x in s]==[("romero", o, "romero", True)]
sys.exit(0 if ok else 1)' "$OWN" || return 1
  # a spectator just Ready may have no picture for some seconds (Odamex still connecting), then one still picture: two frames 2 s apart
  # that differ, tried for 60 s (as DM34; a run of 36afa93 failed on one try, 7044 and 7044 bytes)
  host_moves() { "$MESH" host watch frame romero >"$STATE/host1.jpg" 2>/dev/null && sleep 2 &&
    "$MESH" host watch frame romero >"$STATE/host2.jpg" 2>/dev/null && python3 -c 'import sys
a, b = (open(f, "rb").read() for f in sys.argv[1:3])
sys.exit(0 if all(x[:2] == b"\xff\xd8" and x[-2:] == b"\xff\xd9" and len(x) > 1000 for x in (a, b)) and a != b else 1)' "$STATE/host1.jpg" "$STATE/host2.jpg"; }
  local moved=0; wait_for 60 host_moves || moved=1
  python3 -c 'import sys; a, b = (open(f, "rb").read() for f in sys.argv[1:3]); print("host frames:", len(a), len(b), "bytes; changed:", a != b)' \
    "$STATE/host1.jpg" "$STATE/host2.jpg" 2>/dev/null
  [ "$moved" = 0 ] || return 1
  say host "the host's frames come through the API server to its own pod: nothing new listens, the mesh carries no frame for the host"
  [ -z "$(HK get pod doom-watch-romero -o jsonpath='{.spec.containers[*].ports[*].hostPort}')" ] && console_frames; }
renew_in_place() { # #163: the host's own machine renewed in place (same key, a later end, still Ready); a pool place refused; a player fetches
  # with its own kubeconfig; a certificate that is not this machine's is refused by Nebula and the old one comes back
  say host "the host renews a machine's mesh certificate in place: the same key signed again for a later end, installed and checked there"
  local nc="$POC/.cache/nebula-cert" b="$STATE/bundles/$OWN" before after o k0 k1
  info() { "$nc" print -json -path "$1" | python3 -c 'import json,sys; c=json.load(sys.stdin)[0]; print(c["details"]["notAfter"], c["publicKey"])'; }
  read -r before k0 <<<"$(info "$b/host.crt")" || return 1
  o=$("$MESH" host renew "$OWN" --for 6h --push 2>&1); printf '%s\n' "$o" | told host "mesh host renew $OWN --for 6h --push"
  printf '%s\n' "$o" | grep -q "^renewed $OWN: " && printf '%s\n' "$o" | grep -q "Nebula took the new certificate" || return 1
  read -r after k1 <<<"$(info "$b/host.crt")" || return 1
  [ "$k1" = "$k0" ] && [[ "$after" > "$before" ]] || { echo "key $k0 -> $k1, end $before -> $after"; return 1; }
  [ "$(incus exec "emesh-$OWN" -- cat /etc/nebula/host.crt)" = "$(cat "$b/host.crt")" ] || { echo "$OWN does not run the renewed certificate"; return 1; }
  sleep 15; ready "$OWN" || { echo "$OWN is not Ready after the renewal"; return 1; }
  echo "$OWN: the same key, its end $before -> $after, Ready"
  say host "a pool place is not renewed: its certificate ends with its lease"
  o=$("$MESH" host renew romero 2>&1); rc=$?
  printf '%s\n' "$o" | told host "mesh host renew romero"
  [ "$rc" = 3 ] && printf '%s\n' "$o" | grep -q "pool place" || { echo "rc=$rc"; return 1; }
  say player "romero's machine fetches a renewal from his own namespace with his own kubeconfig (here his current certificate: already installed)"
  k create configmap mesh-cert -n play-romero --from-file=host.crt=/dev/stdin --dry-run=client -o yaml <"$STATE/bundles/romero/host.crt" | k apply -f - >/dev/null &&
  o=$(P romero renew 2>&1) && printf '%s\n' "$o" | told player "sudo edge-mesh renew" && printf '%s\n' "$o" | grep -q "already installed" || { echo "$o"; return 1; }
  k delete configmap mesh-cert -n play-romero --ignore-not-found >/dev/null
  say host "a certificate that is not this machine's (carmack's, another key) is refused by Nebula, and the old one comes back"
  incus file push -q "$STATE/bundles/carmack/host.crt" "emesh-$OWN/root/not-mine.crt" || { echo "push of carmack's certificate failed"; return 1; }
  incus file push -q "$POC/edge-mesh" "emesh-$OWN/root/edge-mesh.check" || { echo "push of edge-mesh failed"; return 1; }
  o=$(incus exec "emesh-$OWN" -- sh /root/edge-mesh.check renew /root/not-mine.crt 2>&1); rc=$?
  printf '%s\n' "$o" | told host "on $OWN: sudo edge-mesh renew <carmack's certificate>"
  if [ "$(incus exec "emesh-$OWN" -- cat /etc/nebula/host.crt)" != "$(cat "$b/host.crt")" ]; then   # never leave the machine on another's certificate
    incus file push -q "$b/host.crt" "emesh-$OWN/etc/nebula/host.crt"; incus exec "emesh-$OWN" -- sh -c 'kill -HUP $(pidof nebula)'
    echo "$OWN was left on another certificate: restored"; return 1
  fi
  # refused by Nebula itself (the key is not this machine's), not by the wait running out
  [ "$rc" = 4 ] && printf '%s\n' "$o" | grep -q "the old certificate is back" && printf '%s\n' "$o" | grep -q "Could not load client cert" || {
    echo "rc=$rc"; return 1; }
  sleep 10; ready "$OWN"; }
console_frames() { # the same frames as the Watch view gets them: the console daemon's GET /api/v1/watch/romero/frame with the link's token,
  # through its persistent channel (watcher.Tap), the daemon's own environment and its rate limit; then the daemon stops (nothing later needs it)
  local web="127.0.0.1:${DOOM_WEB_PORT:-18093}" link tok pid rc=0
  "$MESH" host console --web "$web" >>"$LOG" 2>&1 & pid=$!
  wait_for 30 python3 -c "import socket; socket.create_connection(('${web%:*}', ${web##*:}), 2)" && link=$("$MESH" host console url --web "$web") || { kill "$pid"; wait "$pid" 2>/dev/null; return 1; }
  tok="${link##*#t=}"
  local get; get=$(cat <<'PY'
import sys, time, urllib.request
t = sys.stdin.readline().strip()
got = []
for _ in range(20):   # the first answers may be 502 while the channel opens
    try:
        r = urllib.request.urlopen(urllib.request.Request(sys.argv[1], headers={"Authorization": "Bearer " + t}), timeout=30)
        b = r.read()
        if r.headers.get("Content-Type") == "image/jpeg" and b[:2] == b"\xff\xd8" and b[-2:] == b"\xff\xd9":
            got.append(b)
    except Exception:
        pass
    if len(got) >= 2 and got[-1] != got[0]:
        break
    time.sleep(1)
print("console daemon frames:", len(got), "JPEGs; changed:", len(got) >= 2 and got[-1] != got[0])
sys.exit(0 if len(got) >= 2 and got[-1] != got[0] else 1)
PY
)
  printf '%s\n' "$tok" | python3 -c "$get" "http://$web/api/v1/watch/romero/frame" || rc=1
  kill "$pid" 2>/dev/null; wait "$pid" 2>/dev/null; return $rc; }
guard_try() { # guard_try <what> <python expression on the pod text t>: a server-side dry run in watch-host (every admission runs, nothing is made)
  # small and valid (request <= limit, else the API refuses the object before any admission): the client (400m, 384Mi) and the spectator
  # (300m, 256Mi) already count against watch-host's 1000m and 1024Mi; a refusal must be the guard's, not the quota's or the schema's
  "$POC/doom/pod.sh" client "$DOOM_IMG" guard-probe |
    sed 's/requests: {cpu: 200m, memory: 128Mi}, limits: {cpu: 400m, memory: 384Mi/requests: {cpu: 50m, memory: 64Mi}, limits: {cpu: 100m, memory: 128Mi/' | python3 -c "import sys; t=sys.stdin.read(); sys.stdout.write($2)" |
    k -n watch-host apply --dry-run=server -o json -f - 2>&1; }
watcher_guard() { # each case is refused by poc/watcher-policy.yaml itself: Kyverno lets nodeName cp through (cp is own), and the cp taint is not a trust taint
  local o
  o=$(guard_try nodeName 't.replace("spec:\n", "spec:\n  nodeName: cp\n", 1)'); echo "nodeName cp: $o" | head -3
  echo "$o" | grep -q "may not set spec.nodeName" || return 1
  o=$(guard_try toleration 't.replace("spec:\n", "spec:\n  tolerations: [{key: node-role.kubernetes.io/control-plane, operator: Exists, effect: NoSchedule}]\n", 1)')
  echo "control-plane toleration: $o" | head -3; echo "$o" | grep -q "may not tolerate the control plane" || return 1
  o=$(guard_try everything 't.replace("spec:\n", "spec:\n  tolerations: [{operator: Exists}]\n", 1)')   # an empty key tolerates every taint
  echo "tolerate everything: $o" | head -3; echo "$o" | grep -q "may not tolerate the control plane" || return 1
  o=$(guard_try shareable 't.replace("labels: {app: guard-probe}", "labels: {app: guard-probe, edge-mesh/sensitivity: shareable}", 1)')
  echo "shareable: $o" | head -3; echo "$o" | grep -q "a watcher pod is private" || return 1
  # positive control: the plain pod is admitted, and what admission made of it keeps it off every control plane
  o=$(guard_try plain 't') || { echo "$o"; return 1; }
  echo "$o" | python3 -c 'import json,sys; p=json.load(sys.stdin); e=p["spec"]["affinity"]["nodeAffinity"]["requiredDuringSchedulingIgnoredDuringExecution"]["nodeSelectorTerms"][0]["matchExpressions"]; print("admitted, affinity:", e); sys.exit(0 if {"key":"node-role.kubernetes.io/control-plane","operator":"DoesNotExist"} in e else 1)'; }
play_post() { # play_post <node> <token> <url> <json>: the HTTP status of one POST /input from that node (000: no answer); token on stdin
  printf '%s\n' "$2" | incus exec "emesh-$1" -- python3 -c 'import sys,urllib.request,urllib.error; u,b=sys.argv[1],sys.argv[2].encode(); t=sys.stdin.readline().strip()
q=urllib.request.Request(u,data=b,method="POST",headers={"Authorization":"Bearer "+t,"Content-Type":"application/json"})
try: print(urllib.request.urlopen(q,timeout=5).status)
except urllib.error.HTTPError as e: print(e.code)
except Exception: print("000")' "$3" "$4"; }
play_joins() { [ "$(server_log | grep -c 'petersen joined the game')" -gt "$PLAY_JOINED" ]; }
play_up() { # #102: petersen plays romero's game from her own node, the way her console's Play button does it (pod.sh player, her kubeconfig)
  say player "petersen plays from her browser: her own game client runs on her machine, and only the picture and her keys cross to her tab"
  PLAY_JOINED=$(server_log | grep -c 'petersen joined the game')
  PLAY_TOKEN=$(python3 -c 'import secrets; print(secrets.token_hex(32))') || return 1
  K petersen delete pod doom-client --ignore-not-found --wait=true >/dev/null || return 1   # her robot is done: its quota goes to her own game
  WATCH_TOKEN="$PLAY_TOKEN" "$POC/doom/pod.sh" player "$DOOM_IMG" romero petersen | K petersen apply -f - >/dev/null &&
  K petersen wait --for=condition=Ready pod/doom-play-romero --timeout=240s || return 1
  local node; node=$(K petersen get pod doom-play-romero -o jsonpath='{.spec.nodeName}'); PLAY_IP=$(K petersen get pod doom-play-romero -o jsonpath='{.status.podIP}')
  echo "play pod on $node, pod IP $PLAY_IP, hostPort '$(K petersen get pod doom-play-romero -o jsonpath='{.spec.containers[*].ports[*].hostPort}')'"
  [ "$node" = petersen ] && [ -z "$(K petersen get pod doom-play-romero -o jsonpath='{.spec.containers[*].ports[*].hostPort}')" ] &&
    [ "$(K petersen get pod doom-play-romero -o jsonpath='{.spec.containers[0].imagePullPolicy}')" = Never ] && wait_for 90 play_joins || return 1
  show host "kubectl exec -n play-romero doom-server -- grep 'petersen joined the game' /tmp/server.log" \
    k exec -n play-romero doom-server -- grep 'petersen joined the game' /tmp/server.log; }
play_frame_ok() { watch_frame petersen "$PLAY_TOKEN" "$1/frame" >/dev/null; }   # a function: the secret reaches no command line
play_keys() { # #102 (WB07, WB08, the spike's numbers): from her node her keys move her game; nothing else gets in
  local url="http://$PLAY_IP:17777" d="$OUTD/play"; mkdir -p "$d"
  # the stream starts a few seconds after the server says she joined (the client types `join` first): wait for her first frame
  wait_for 30 play_frame_ok "$url" || { echo "no frame from her pod in 30 s"; return 1; }
  local c; c=$(play_post petersen "" "$url/input" '{"down":["ArrowLeft"]}'); echo "no secret: $c"; [ "$c" = 401 ] || return 1
  c=$(play_post petersen "$PLAY_TOKEN" "$url/input" '{"down":["`"]}'); echo "the console key: $c"; [ "$c" = 400 ] || return 1
  c=$(play_post petersen "$PLAY_TOKEN" "$url/input" '{"down":["Return"]}'); echo "Enter: $c"; [ "$c" = 400 ] || return 1
  c=$(play_post carmack "$PLAY_TOKEN" "$url/input" '{"down":["ArrowLeft"]}'); echo "from carmack's node: $c (000: no answer)"; [ "$c" = 000 ] || return 1
  watch_frame petersen "$PLAY_TOKEN" "$url/frame" >"$d/c.jpg" && sleep 1.5 && watch_frame petersen "$PLAY_TOKEN" "$url/frame" >"$d/d.jpg" || return 1   # no keys
  diff_of() { cat "$1" "$2" | K petersen exec -i doom-play-romero -- ffmpeg -hide_banner -f image2pipe -c:v mjpeg -i - \
    -vf "tblend=all_mode=difference,signalstats,metadata=print:key=lavfi.signalstats.YAVG" -f null - 2>&1 | sed -n 's/.*YAVG=\([0-9.]*\).*/\1/p' | tail -1; }
  # what a turn changes depends on what is in front of her (one wall for another: 7.97 once, 16 to 24 as a rule): up to three turns, one must
  # pass; keys that do nothing give about 0 in all three
  local idle moved turn ok=1; idle=$(diff_of "$d/c.jpg" "$d/d.jpg")
  for turn in 1 2 3; do
    watch_frame petersen "$PLAY_TOKEN" "$url/frame" >"$d/a.jpg" &&
    [ "$(play_post petersen "$PLAY_TOKEN" "$url/input" '{"down":["ArrowLeft"]}')" = 204 ] && sleep 1.5 &&
    [ "$(play_post petersen "$PLAY_TOKEN" "$url/input" '{"up":["ArrowLeft"]}')" = 204 ] && sleep 0.3 &&
    watch_frame petersen "$PLAY_TOKEN" "$url/frame" >"$d/b.jpg" || return 1
    moved=$(diff_of "$d/a.jpg" "$d/b.jpg")
    echo "mean luma difference: without keys $idle, after 1.5 s of ArrowLeft $moved (turn $turn)"
    python3 -c 'import sys; i,m=float(sys.argv[1] or 0),float(sys.argv[2] or 0); sys.exit(0 if m >= 8 and m > 2*i else 1)' "$idle" "$moved" && { ok=0; break; }
  done
  # the spike's numbers: the round trip of one key and of one frame, from her node to her pod (median of 10)
  printf '%s\n' "$PLAY_TOKEN" | incus exec emesh-petersen -- python3 -c 'import sys,time,statistics,urllib.request; t=sys.stdin.readline().strip(); u=sys.argv[1]
h={"Authorization":"Bearer "+t,"Content-Type":"application/json"}
def ms(f):
    s=time.monotonic(); f(); return (time.monotonic()-s)*1000
k=[ms(lambda: urllib.request.urlopen(urllib.request.Request(u+"/input",data=b"{\"down\":[\"1\"],\"up\":[\"1\"]}",method="POST",headers=h),timeout=5).read()) for _ in range(10)]
f=[ms(lambda: urllib.request.urlopen(urllib.request.Request(u+"/frame",headers=h),timeout=5).read()) for _ in range(10)]
print("spike: key round trip %.1f ms, frame round trip %.1f ms (median of 10, from her node); frames at 10 per second" % (statistics.median(k), statistics.median(f)))' "$url"
  return $ok; }
host_game() { # #102, host mode: game stop ends romero's server (typed confirmation on the web); game start brings it back, on his node
  out_has "game: romero's server stopped" show host "mesh host game stop romero" "$MESH" host game stop romero &&
  wait_for 60 sh -c "[ -z \"\$(\"$POC/kc\" get pod doom-server -n play-romero --ignore-not-found -o name)\" ]" &&
  [ -z "$(k get service doom -n play-romero --ignore-not-found -o name)" ] || return 1
  out_has "game: romero's server starting" show host "mesh host game start romero" "$MESH" host game start romero &&
  K romero wait --for=condition=Ready pod/doom-server --timeout=240s && wait_for 60 srv_init &&
  [ "$(k get pod doom-server -n play-romero -o jsonpath='{.spec.nodeName}')" = romero ] &&
  out_has "runs already" "$MESH" host game start romero &&
  K petersen delete pod doom-play-romero --ignore-not-found --wait=false >/dev/null; }
agent_joins() { # #211: an AI agent plays from petersen's machine, which joined by invite. As her own account (no root), with what docs/JOIN.md
  # installs there: `edge-mesh agent start` puts her player in romero's game, a program that speaks MCP gives it orders through
  # `edge-mesh agent mcp`, and the game shows them done. No model: poc/seat_probe.py says the same a model would
  local lib=/usr/local/lib/edge-mesh/poc o rc joined
  incus exec emesh-petersen -- sh -c "id -u player >/dev/null 2>&1 || useradd -m -s /bin/sh player; mkdir -p $lib/doom" &&
  tar cf - --exclude=__pycache__ -C "$POC" console page/page.py page/seal.py page/news.py page/live.py page/panelspec.py page/drive.py admission.py expiries.py pool.py \
    meshlock.py participant.py party.py watcher.py seat_mcp.py seat_agent.py seat_talk.py seat_web.py doom/pod.sh | incus exec emesh-petersen -- tar xf - -C "$lib" &&
  incus file push -q "$POC/seat_probe.py" emesh-petersen/usr/local/bin/seat_probe.py &&
  incus exec emesh-petersen -- python3 "$lib/console/player.py" install-kubeconfig --source /etc/edge-mesh/kubeconfig --user player >/dev/null || return 1
  as_player() { local c; printf -v c '%q ' "$@"; incus exec emesh-petersen -- su - player -c "$c"; }
  joined=$(server_log | grep -c 'petersen joined the game')
  K petersen wait --for=delete pod/doom-play-romero --timeout=60s >/dev/null 2>&1   # DM33 let go of it
  say player "petersen's own AI agent plays for her: her player joins romero's game with a seat for it"
  show player "edge-mesh agent start romero --image $DOOM_IMG" as_player /usr/local/bin/edge-mesh agent start romero --image "$DOOM_IMG" || return 1
  [ "$(server_log | grep -c 'petersen joined the game')" -gt "$joined" ] && [ "$(K petersen get pod doom-agent -o jsonpath='{.spec.nodeName}')" = petersen ] || return 1
  show player "an agent's calls, over edge-mesh agent mcp" as_player python3 /usr/local/bin/seat_probe.py /usr/local/bin/edge-mesh agent mcp || return 1
  # #227: petersen takes the control lease on her own doom-agent; MCP orders are refused until she hands it back
  show player "petersen takes the control lease; MCP order is refused until handed back" as_player python3 - <<'PY' || return 1
import json, subprocess, sys, time
sys.path.insert(0, "/usr/local/lib/edge-mesh/poc")
import seat_mcp
s = seat_mcp.Seat(["/usr/local/bin/edge-mesh", "kubectl", "exec", "-i", "doom-agent", "--"])
st = s.lease("human")
assert st["controller"] == "human", st
for _ in range(20):
    if s.look().get("controller") == "human":
        break
    time.sleep(0.4)
else:
    sys.exit("seat.json never showed controller=human")
try:
    s.order({"do": "hunt", "seconds": 5})
    sys.exit("order succeeded while human held the lease")
except RuntimeError as e:
    assert "human holds the control lease" in str(e), e
    print("MCP order during human lease:", e)
st2 = s.lease("agent")
assert st2["controller"] == "agent", st2
for _ in range(20):
    if s.look().get("controller") == "agent":
        break
    time.sleep(0.4)
else:
    sys.exit("seat.json never returned to controller=agent")
v = s.order({"do": "hold", "seconds": 6})
assert (v.get("order") or {}).get("do") == "hold", v.get("order")
print("after handover back to agent:", v.get("controller"), v.get("order"))
PY
  # nobody else's: carmack's credential does not reach her seat, and the pod itself holds no credential
  o=$(K carmack exec -n play-petersen doom-agent -- cat /tmp/seat.json 2>&1); rc=$?; echo "carmack asks for her seat: exit $rc: $o" | tail -2; [ "$rc" -eq 13 ] || return 1
  K petersen exec doom-agent -- test ! -e /var/run/secrets/kubernetes.io || return 1
  joined=$(server_log | grep -c 'petersen disconnected')
  out_has "left the game" as_player /usr/local/bin/edge-mesh agent stop && [ -z "$(K petersen get pod doom-agent --ignore-not-found -o name)" ] &&
    [ "$(server_log | grep -c 'petersen disconnected')" -gt "$joined" ] || { echo "the server still has her player"; server_log | tail -4; return 1; }; }
watch_cap() { # WB05: the host's spectator counts against watch-host's quota (the cap on the host's views); at the cap one more is refused
  # by the API server. Also the measure the cap is sized from: the spectator's real CPU over 20 s, from its own cgroup (cpu.stat).
  local u1 u2 q rq used o
  u1=$(HK exec doom-watch-romero -- sh -c 'grep usage_usec /sys/fs/cgroup/cpu.stat' | awk '{print $2}') && sleep 20 &&
  u2=$(HK exec doom-watch-romero -- sh -c 'grep usage_usec /sys/fs/cgroup/cpu.stat' | awk '{print $2}') || return 1
  echo "spectator CPU (following romero's robot): $(( (u2 - u1) / 20000 ))m over 20 s; its limit $(HK get pod doom-watch-romero -o jsonpath='{.spec.containers[0].resources.limits.cpu}'), its request $(HK get pod doom-watch-romero -o jsonpath='{.spec.containers[0].resources.requests.cpu}')"
  rq=$(HK get resourcequota -o jsonpath='{.items[0].metadata.name}') && q=$(HK get resourcequota "$rq" -o json) || return 1
  echo "$q" | python3 -c 'import json,sys; s=json.load(sys.stdin)["status"]; print("watch-host quota: hard", s["hard"], "used", s["used"])'
  used=$(echo "$q" | python3 -c 'import json,sys; u=json.load(sys.stdin)["status"]["used"]; print(u.get("pods","0"))')
  echo "$q" | python3 -c 'import json,sys; u=json.load(sys.stdin)["status"]["used"]; c=u.get("limits.cpu","0"); m=int(c[:-1]) if c.endswith("m") else int(float(c)*1000); sys.exit(0 if m >= 300 else 1)' || { echo "the spectator is not counted"; return 1; }
  say host "the host's views have a cap: watch-host's quota. Lowered to what runs now, one more spectator is refused by the API server"
  HK patch resourcequota "$rq" --type merge -p "{\"spec\":{\"hard\":{\"pods\":\"$used\"}}}" >/dev/null || return 1
  sleep 3   # the quota controller records the new hard limit
  o=$(WATCH_TOKEN=$(printf '%064d' 0) "$POC/doom/pod.sh" watcher "$DOOM_IMG" romero host romero | sed 's/doom-watch-romero/doom-watch-extra/g' | HK apply --dry-run=server -f - 2>&1)
  HK patch resourcequota "$rq" --type merge -p "$(echo "$q" | python3 -c 'import json,sys; print(json.dumps({"spec":{"hard":{"pods":json.load(sys.stdin)["spec"]["hard"]["pods"]}}}))')" >/dev/null || return 1
  echo "one more spectator at the cap: $o"; echo "$o" | grep -q "exceeded quota"; }
host_watch_closes() { # romero's second robot ended; the host leaves (the party closes), then removes its watcher
  wait "$BOT2" && grep -q 'left the game' "$STATE/romero2.out" || { cat "$STATE/romero2.out"; return 1; }
  out_has "watcher: left romero" show host "mesh host watch leave romero" "$MESH" host watch leave romero &&
  out_has "watcher: stopped the spectator of romero" show host "mesh host watch stop romero" "$MESH" host watch stop romero &&
  [ ! -e "$STATE/watch/romero.token" ] && ! "$MESH" host watch frame romero >/dev/null 2>&1 &&
  [ -z "$(k get networkpolicies -n watch-host -l edge-mesh/party -o name)" ] && [ -z "$(k get networkpolicies -n play-romero party-watch-host --ignore-not-found -o name)" ] &&
  wait_for 60 host_closed && out_has "watcher: removed" "$MESH" host watch down &&
  [ -z "$(k get namespace watch-host --ignore-not-found -o name)" ] && out_has "watcher: none" "$MESH" host watch status; }
# --- the live page (docs/LIVE-PAGE.md, #113): the house match on hostpc, a page server here, the streamer between them -------------------
HouseK() { k -n house "$@"; }
house_log() { HouseK exec doom-server -- cat /tmp/server.log; }
house_says() { house_log | grep -q "$1"; }
house_joined() { [ "$(house_log | grep -c "$1 joined the game")" -gt 0 ]; }
house_kicked() { house_log | grep -q "$1 was kicked from the server"; }
house_dump() { # a failed house step says what the house looked like: its pods, Service, the server's and robots' last lines, the streamer's
  echo "---- the house when the step failed"; HouseK get pods,services,endpoints -o wide 2>&1
  echo "-- server log"; house_log 2>&1 | tail -n 15
  local p; for p in doom-bot-a doom-bot-b doom-watch-house doom-watch-house-b; do echo "-- $p"; HouseK logs "$p" --tail=12 2>&1; done
  echo "-- streamer"; tail -n 15 "$STATE/house/streamer.log" 2>&1; [ ! -f "$STATE/livepage/page.log" ] || { echo "-- page"; tail -n 10 "$STATE/livepage/page.log"; }; }
dumped() { "$@" || { house_dump; return 1; }; }   # step DMxx "..." dumped <the step's function>
# #121: the house's robots get different brains, so a match compares them: robot-a reflex (it looks at its screen), robot-b the old pattern
export HOUSE_BRAIN_A="${HOUSE_BRAIN_A:-reflex}" HOUSE_BRAIN_B="${HOUSE_BRAIN_B:-pattern}"
brains() { # #121: both brains run as asked, robot-a reads its own screen, each robot's CPU measured; frags are data, never PASS (DESIGN.md)
  local secs="${BRAIN_SECONDS:-300}" r a0 b0 a1 b1 s1 s2 n1 n2
  say host "the robots' brains: robot-a looks at its own screen (reflex), robot-b plays the old pattern; ${secs} s of the match, each robot's CPU measured"
  [ "$(HouseK get pod doom-bot-a -o jsonpath='{.spec.containers[0].command[2]}' | grep -o 'BRAIN=[a-z]*')" = "BRAIN=$HOUSE_BRAIN_A" ] &&
    [ "$(HouseK get pod doom-bot-b -o jsonpath='{.spec.containers[0].command[2]}' | grep -o 'BRAIN=[a-z]*')" = "BRAIN=$HOUSE_BRAIN_B" ] || { echo "the robots' brains are not $HOUSE_BRAIN_A and $HOUSE_BRAIN_B"; return 1; }
  # Odamex's obituaries name the killer as "<killer>'s <weapon>" ("was shot by", "chewed on", "rode", "almost dodged") or end "by <killer>.";
  # chat lines are not obituaries
  frags() { house_log | grep -v '<CHAT>' | grep -cE "(^| )$1's |by $1\.\$"; }
  cpu() { HouseK exec "$1" -- sh -c 'grep -E "^(usage|throttled)_usec" /sys/fs/cgroup/cpu.stat' | awk '{printf "%s ", $2}'; }
  restarts() { HouseK get pod doom-bot-a doom-bot-b -o jsonpath='{.items[*].status.containerStatuses[0].restartCount}'; }
  [ "$HOUSE_BRAIN_A" != reflex ] || wait_for 90 sees doom-bot-a ||
    { echo "robot-a's brain is reflex but nothing reads its screen (no fresh reading in its pod)"; return 1; }
  a0=$(frags robot-a); b0=$(frags robot-b); s1="$(cpu doom-bot-a)| $(cpu doom-bot-b)"; n1=$(restarts)
  sleep "$secs"
  a1=$(frags robot-a); b1=$(frags robot-b); s2="$(cpu doom-bot-a)| $(cpu doom-bot-b)"; n2=$(restarts)
  [ "$n1" = "$n2" ] || { echo "a robot restarted during the window ($n1 -> $n2): its CPU cannot be compared"; return 1; }
  r=$(python3 - "$secs" "$s1" "$s2" <<'PYEOF'
import sys
secs = float(sys.argv[1])
def parse(x):
    out = []
    for part in x.split("|"):
        v = part.split()
        if len(v) != 2:
            raise SystemExit("unread")
        out.append((int(v[0]), int(v[1])))
    return out
try:
    a, b = parse(sys.argv[2]), parse(sys.argv[3])
except SystemExit:
    print("unread"); sys.exit()
d = [(b[i][0] - a[i][0], b[i][1] - a[i][1]) for i in range(2)]
if any(u <= 0 or t < 0 for u, t in d):
    print("unread"); sys.exit()
print(" ".join(f"{u / secs / 1000:.0f}m {100 * t / (secs * 1e6):.1f}%" for u, t in d))
PYEOF
)
  [ "$r" != unread ] || { echo "the robots' CPU could not be read twice (an exec failed, or a counter went back)"; return 1; }
  set -- $r
  { echo "brains over ${secs} s: robot-a ($HOUSE_BRAIN_A) $((a1 - a0)) frags, CPU $1, throttled $2 of the time; robot-b ($HOUSE_BRAIN_B) $((b1 - b0)) frags, CPU $3, throttled $4"
    echo "frags are data, not a condition (DESIGN.md: robots may or may not meet); the CPU numbers go to docs/CAPACITY.md (#143)"; } |
    told host "kubectl exec -n house doom-bot-a|b -- cat /sys/fs/cgroup/cpu.stat   (twice, ${secs} s apart; frags from the server's obituaries)"; }
drive_lag() { # #172: from a key sent to the page to the robot's pod: a watcher reads the pod's /tmp/drive every 20 ms through one exec
  # opened before (so no exec's own latency is in the number); six presses and releases, the median against the target
  say host "how long a visitor's key takes to reach the robot: the page holds the host's pull until it changes, one channel stays open to the robot"
  local out; out=$(python3 - "$LIVE" "$POC/kc" <<'PYEOF'
import hashlib, http.client, json, statistics, subprocess, sys, threading, time, urllib.parse
u = urllib.parse.urlsplit(sys.argv[1]); kc = sys.argv[2]
def call(method, path, body=None, cookie=None):
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=20)
    h = {"Content-Type": "application/json"} if body is not None else {}
    if cookie: h["Cookie"] = cookie
    c.request(method, path, None if body is None else json.dumps(body), h)
    r = c.getresponse(); d = r.read(); c.close()
    return r.status, r.getheader("Set-Cookie") or "", json.loads(d) if d else None
def claim():
    _, _, ch = call("GET", "/api/v1/challenge"); n = 0
    while int.from_bytes(hashlib.sha256(f"{ch['challenge']}:{n}".encode()).digest(), "big") >> (256 - ch["difficulty"]): n += 1
    return call("POST", "/api/v1/live/drive", {"robot": "robot-a", "challenge": ch["challenge"], "nonce": str(n)})
code, ck, b = claim()
if code == 429 and isinstance(b, dict) and b.get("error") == "rest":   # DM41 drove from this address just before: wait out its rest
    print("the address drove a moment ago (DM41): waiting out the page's rest", file=sys.stderr); time.sleep(125)
    code, ck, b = claim()
if code != 201: sys.exit(f"claim: {code} {b}")
cookie = ck.split(";")[0]
seen = []   # (time, content) as the watcher reads them
w = subprocess.Popen([kc, "exec", "-n", "house", "doom-bot-a", "--", "sh", "-c", "while :; do cat /tmp/drive 2>/dev/null; echo; sleep 0.02; done"],
                     stdout=subprocess.PIPE, text=True)
def read():
    for line in w.stdout:
        seen.append((time.monotonic(), line.strip()))
threading.Thread(target=read, daemon=True).start()
time.sleep(3)
lags = []
for keys in (["fire"], [], ["up"], [], ["left"], []):
    want = json.dumps({"hold": sorted(keys)})
    t0 = time.monotonic()
    call("POST", "/api/v1/live/drive/keys", {"hold": keys}, cookie)
    end = t0 + 5
    while time.monotonic() < end:
        hit = [t for t, c in seen if t >= t0 and c == want]
        if hit:
            lags.append((hit[0] - t0) * 1000); break
        time.sleep(0.005)
    else:
        lags.append(None)
    for _ in range(3):                       # held: sent again as the browser does, so the hold stays fresh
        time.sleep(0.4); call("POST", "/api/v1/live/drive/keys", {"hold": keys}, cookie)
w.kill()
# taken and with no key held, the robot waits for its driver: its file stays fresh (the brain plays on by itself when it is older than 1.5 s)
call("POST", "/api/v1/live/drive/keys", {"hold": []}, cookie); time.sleep(4)
ages = []
for _ in range(5):
    r = subprocess.run([kc, "exec", "-n", "house", "doom-bot-a", "--", "python3", "-c",
                        "import os,time;print(time.time()-os.stat('/tmp/drive').st_mtime, open('/tmp/drive').read().strip())"], capture_output=True, text=True)
    age, _, body = r.stdout.strip().partition(" ")
    ages.append(float(age) if age and json.loads(body) == {"hold": []} else 99.0); time.sleep(0.4)
print("no key held for 4 s and more: the robot's file is " + ", ".join(f"{x:.1f}" for x in ages) + " s old (it waits while under 1.5)")
# #180: what the driver sees: held left for 4 s the view turns, so every new frame differs; frames sampled every 0.2 s
def shot():
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
    c.request("GET", "/api/v1/live/frame?view=0&t=%d" % time.time_ns()); r = c.getresponse(); d = r.read(); c.close()
    return hashlib.sha1(d).hexdigest() if r.status == 200 else None
def turn():
    hashes = []; end = time.monotonic() + 4; nxt = 0
    while time.monotonic() < end:
        if time.monotonic() >= nxt:
            call("POST", "/api/v1/live/drive/keys", {"hold": ["left"]}, cookie); nxt = time.monotonic() + 0.4
        hashes.append(shot()); time.sleep(0.2)
    return sum(1 for a, b in zip(hashes, hashes[1:]) if a and b and a != b), len(hashes)
changes, samples = turn()
if changes < 6:   # the robot's 600 s session may end right then (before the drive began, #186: it leaves, joins again, its spectator follows again): once more
    print(f"turning: {changes} new frames of {samples}; the robot may have been between sessions: again in 20 s", file=sys.stderr)
    time.sleep(20); changes, samples = turn()
at = None   # #177: the driver, and only the driver, is told where the robot is: across, down (thousandths of the map's picture), heading
for _ in range(20):
    at = ((call("GET", "/api/v1/live/drive", None, cookie)[2] or {}).get("session") or {}).get("at")
    if at: break
    call("POST", "/api/v1/live/drive/keys", {"hold": ["left"]}, cookie); time.sleep(0.5)
others = (call("GET", "/api/v1/live/drive")[2] or {})
call("POST", "/api/v1/live/drive/release", {}, cookie)
got = [x for x in lags if x is not None]
print("key to robot, ms: " + ", ".join("-" if x is None else f"{x:.0f}" for x in lags) +
      (f" | median {statistics.median(got):.0f} ms" if got else ""))
print(f"what the driver sees (#180): turning left for 4 s, {changes} new frames of {samples} samples")
print(f"where the robot is, as its driver is told (#177): {at}; without the driver's cookie: {others.get('session')}")
sys.exit(0 if at and len(at) == 3 and others.get("session") is None and len(got) == len(lags) and statistics.median(got) < 500 and changes >= 6 and max(ages) < 1.5 else 1)
PYEOF
); local rc=$?; printf '%s\n' "$out" | told host "a visitor's key to the robot's pod, measured (#172; the target: under 500 ms)"; return $rc; }
drive_session() { # #186: robot-a's 600 s session runs out while its keys come (written where the streamer writes them): the same brain, in the
  # same game, plays on; nobody drives for a minute: that session ends and the next one begins. Up to 11 minutes of waiting for its end
  say host "robot-a's 10-minute session runs out while someone drives it: it stays in the match, and leaves only a minute after the last key"
  local out rc
  out=$(HouseK exec -i doom-bot-a -- python3 - 2>&1 <<'PYEOF'
import json, os, sys, time
def brain():   # its pid and the seconds left in its session
    for p in filter(str.isdigit, os.listdir("/proc")):
        try:
            argv = open(f"/proc/{p}/cmdline").read().split("\0")
            if len(argv) > 2 and argv[1].endswith("/brain.py"):
                start = int(open(f"/proc/{p}/stat").read().rsplit(")", 1)[1].split()[19]) / os.sysconf("SC_CLK_TCK")
                return p, float(argv[argv.index("--seconds") + 1]) - (float(open("/proc/uptime").read().split()[0]) - start)
        except (OSError, ValueError):
            pass
    return None, 0
def alive(p): return brain()[0] == p
limit = time.monotonic() + 700
while True:
    pid, left = brain()
    if pid and left > 12: break
    if time.monotonic() > limit: sys.exit("no session with time left")
    time.sleep(2)
time.sleep(left - 10)
if not alive(pid): sys.exit("the brain ended before its time")
end = time.monotonic() + 10
def hold(keys):
    with open("/tmp/drive.new", "w") as f: json.dump({"hold": keys}, f)
    os.rename("/tmp/drive.new", "/tmp/drive")
while time.monotonic() < end + 10: hold(["left"]); time.sleep(0.5)
hold([]); print("no key held", flush=True)
time.sleep(15)                      # between two keys nothing is written
if not alive(pid): sys.exit("the session ended under its driver")
print(f"25 s past its time the same brain (pid {pid}) still plays")
last = time.monotonic()
while alive(pid) and time.monotonic() < last + 90: time.sleep(1)
if alive(pid): sys.exit("the session never ended")
print(f"nobody drives: the session ended {time.monotonic() - end:.0f} s past its time")
PYEOF
  ); rc=$?; printf '%s\n' "$out" | told host "robot-a's session, its time up while driven (#186)"
  return $rc; }
sees() { # a robot's brain looks at its own screen: its latest reading (/tmp/perception.json, written once a second) is fresh (#188: no ffmpeg any more)
  HouseK exec "$1" -- python3 -c 'import os, time; raise SystemExit(time.time() - os.stat("/tmp/perception.json").st_mtime > 5)' >/dev/null 2>&1; }
named() { HouseK exec "doom-bot-$1" -- joined.py "robot-$1" 2>/dev/null; } # #196: the name the server gave robot-<letter> (robot-b3 while an old robot-b is still there)
bot_profile() { # #129: the host changes robot-b's brain (pattern -> reflex) with one verb; only robot-b starts again, and its pod runs the new
  # brain; robot-a's pod is not touched. HOUSE_BRAIN_B (DM40's) would win over the host's choice: unset here, as on a real host
  say host "the host changes robot-b's brain with one verb (poc/brains.yaml's profiles): only robot-b starts again, now reading its own screen"
  local a0 b0 o j; a0=$(HouseK get pod doom-bot-a -o jsonpath='{.metadata.uid}') && b0=$(HouseK get pod doom-bot-b -o jsonpath='{.metadata.uid}') || return 1
  HouseK get pod doom-bot-b -o jsonpath='{.spec.containers[0].command[2]}' | grep -q 'BRAIN=pattern' || { echo "robot-b did not run pattern before"; return 1; }
  o=$(env -u HOUSE_BRAIN_B "$MESH" host bot-profile robot-b reflex 2>&1); printf '%s\n' "$o" | told host "mesh host bot-profile robot-b reflex"
  printf '%s\n' "$o" | grep -q "robot-b starts again with reflex" || return 1
  HouseK wait --for=condition=Ready pod/doom-bot-b --timeout=240s >/dev/null || { echo "robot-b is not Ready again"; return 1; }
  [ "$(HouseK get pod doom-bot-a -o jsonpath='{.metadata.uid}')" = "$a0" ] || { echo "robot-a was restarted too"; return 1; }
  [ "$(HouseK get pod doom-bot-b -o jsonpath='{.metadata.uid}')" != "$b0" ] || { echo "robot-b was not restarted"; return 1; }
  HouseK get pod doom-bot-b -o jsonpath='{.spec.containers[0].command[2]}' | grep -q 'BRAIN=reflex' || { echo "robot-b's pod does not run reflex"; return 1; }
  wait_for 90 sees doom-bot-b || { echo "nothing reads robot-b's screen"; return 1; }
  env -u HOUSE_BRAIN_A -u HOUSE_BRAIN_B "$MESH" host bots 2>/dev/null | told host "mesh host bots"
  j=$(env -u HOUSE_BRAIN_A -u HOUSE_BRAIN_B "$MESH" host bots --json --read-only) && printf '%s' "$j" | python3 -c 'import json,sys
r = {x["robot"]: x for x in json.load(sys.stdin)}
b = r["robot-b"]
sys.exit(0 if (b["profile"], b["runs"], b["from"], b["pod"], b["level"]) == ("reflex", "reflex", "the host'"'"'s choice", "running", 1) else 1)' ||
    { echo "mesh host bots: $j"; return 1; }; }
perceive() { # #130: inside robot-a's own pod, its status bar read from its own screen with the WAD's own font (no model): health, ammo,
  # armour, frags, the ammo counters; the brain keeps its latest reading in /tmp/perception.json (fresh) and counts the events
  say host "what robot-a sees on its own status bar, read inside its pod with the WAD's own font: health, ammo, armour, frags, the events"
  local o i; for i in 1 2 3 4 5 6; do   # dead, the scoreboard hides the bar for a few seconds: tried again
    o=$(HouseK exec doom-bot-a -- python3 /usr/local/bin/perception.py frame --display :99 2>&1) || { echo "$o"; return 1; }
    printf '%s' "$o" | python3 -c 'import json,sys; p=json.load(sys.stdin); sys.exit(0 if p["statusbar"] else 1)' && break
    sleep 3
  done
  printf '%s\n' "$o" | told host "kubectl exec -n house doom-bot-a -- perception.py frame   (one frame of its own screen, read)"
  printf '%s' "$o" | python3 -c 'import json,sys
p = json.load(sys.stdin)
ok = p["statusbar"] and 1 <= p["health"] <= 200 and p["ammo"] is not None and p["armour"] is not None and p["frags"] is not None \
     and all(p[k] is not None and p[k + "_max"] is not None for k in ("bullets", "shells", "rockets", "cells")) and p["cpu_ms"] < 200
sys.exit(0 if ok else 1)' || { echo "not a full reading: $o"; return 1; }
  o=$(HouseK exec doom-bot-a -- python3 -c 'import json,os,time; p=json.load(open("/tmp/perception.json")); print(json.dumps(dict(p, age=round(time.time()-os.stat("/tmp/perception.json").st_mtime,1))))' 2>&1) ||
    { echo "the brain keeps no reading: $o"; return 1; }
  printf '%s\n' "$o" | told host "the brain's own latest reading, /tmp/perception.json in robot-a's pod (written once a second)"
  printf '%s' "$o" | python3 -c 'import json,sys; p=json.load(sys.stdin); sys.exit(0 if p["age"] < 10 and "events" in p else 1)' ||
    { echo "a stale or partial reading: $o"; return 1; }; }
tactics() { # #132: robot-b plays tactical (a state machine on its screen and its status bar; never a rocket at a wall) and robot-a reflex,
  # for 5 minutes in the same match; the server's own obituaries judge them: tactical kills itself with its rockets no more than reflex
  say host "robot-b's brain becomes tactical: it reads its status bar, fights, searches, flees, and never fires a rocket at a wall; 5 minutes against reflex"
  local o t0 log; o=$(env -u HOUSE_BRAIN_B "$MESH" host bot-profile robot-b tactical 2>&1); printf '%s\n' "$o" | told host "mesh host bot-profile robot-b tactical"
  printf '%s\n' "$o" | grep -q "robot-b starts again with tactical" || return 1
  HouseK wait --for=condition=Ready pod/doom-bot-b --timeout=240s >/dev/null || { echo "robot-b is not Ready again"; return 1; }
  HouseK get pod doom-bot-b -o jsonpath='{.spec.containers[0].command[2]}' | grep -q 'BRAIN=tactical' || { echo "robot-b's pod does not run tactical"; return 1; }
  wait_for 90 sees doom-bot-b || { echo "nothing reads robot-b's screen"; return 1; }
  wait_for 90 named b >/dev/null && wait_for 90 named a >/dev/null || { echo "a robot is not in the game"; return 1; }
  local na nb; na=$(named a) nb=$(named b); t0=$(date -u +%Y-%m-%dT%H:%M:%SZ); sleep 300; na="$na,$(named a)" nb="$nb,$(named b)"
  log=$(HouseK logs doom-server --since-time="$t0" 2>/dev/null) || { echo "no server log"; return 1; }
  o=$(HouseK exec doom-bot-b -- cat /tmp/perception.json 2>/dev/null) || o='{}'
  local out rc; out=$(printf '%s' "$log" | python3 -c 'import json,sys
sys.path.insert(0, sys.argv[1]); import brains
log = sys.stdin.read(); seen = json.loads(sys.argv[2] or "{}")
fa, fb = brains.tally(log, sys.argv[3]), brains.tally(log, sys.argv[4])
a, b = fa[2], fb[2]
print(f"the server calls them {sys.argv[3]} and {sys.argv[4]} (at the start, at the end)")
print(f"over 5 minutes, the server'"'"'s own obituaries: robot-a (reflex) {fa[0]} frags, {fa[1]} deaths, {a} rocket suicides; "
      f"robot-b (tactical) {fb[0]} frags, {fb[1]} deaths, {b} rocket suicides")
counts, mind = seen.get("counts") or {}, seen.get("brain") or {}
print(f"robot-b'"'"'s own perception (its status bar): {counts}; its brain: {mind}")
reads = counts.get("reads", 0)
aims, searches, walls = mind.get("aims", 0), mind.get("searches", 0), mind.get("walls", 0)
plays = aims + searches   # #183: it plays (meets the other robot), not only stays alive
print(f"tactical plays: {aims} aims, {searches} searches, {walls} walls")
# #189: it goes for things by the map, and gets there more often than it is stuck. Not a share of its goals: one left for a foe in sight
# is the better move (a run with 10 frags to 2 dropped most of its 35 goals in 32 chases, and got to 11)
goals, reached, stuck = mind.get("goals", 0), mind.get("reached", 0), mind.get("stuck", 0)
print(f"tactical goes for things by the map: {goals} goals, {reached} reached, {mind.get('"'"'chases'"'"', 0)} chases, stuck {stuck} times")
sys.exit(0 if reads > 0 and b <= max(a, 1) and plays > 0 and reached >= 5 and reached > stuck else 1)' "$POC" "$o" "$na" "$nb"); rc=$?
  printf '%s\n' "$out" | told host "tactical against reflex, judged by the server's own obituaries (never an input to a brain)"; return $rc; }
talks() { # #201: a player speaks to a robot on the chat and it answers; the model is a stand-in on this machine: it answers a player, and
  # to a kill or a death it says a number nobody told it, which must never be said
  say host "the robots can talk: the host names a language model (any with the usual address), and robot-a answers whoever speaks to it on the game's chat"
  local d port o i ok=1 fake run; d=$(mktemp -d) || return 1
  cat >"$d/model.py" <<'PY'
import http.server, json, sys
class M(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        good = self.headers.get("Authorization") == "Bearer lab-talk-key" and b["stream"] is True
        t = "Hola! Te escucho, buena partida." if "says to you" in b["messages"][-1]["content"] else "Ya llevo 98765 bajas!"
        self.send_response(200 if good else 401); self.end_headers()
        if good: self.wfile.write(("data: " + json.dumps({"choices": [{"delta": {"content": t}}]}) + "\n\ndata: [DONE]\n\n").encode())
s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), M); print(s.server_port, flush=True); s.serve_forever()
PY
  python3 "$d/model.py" >"$d/port" 2>/dev/null & fake=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do port=$(cat "$d/port"); [ -z "$port" ] || break; sleep 1; done
  (umask 077; echo lab-talk-key >"$d/key")
  "$MESH" host talk on --url "http://127.0.0.1:$port/v1" --model stand-in --key-file "$d/key" >/dev/null &&
  out_has "talk: on, model stand-in, with a key" show host "mesh host talk status" "$MESH" host talk status || { kill "$fake"; rm -rf "$d"; return 1; }
  "$MESH" host talk run >"$d/run.log" 2>&1 & run=$!
  sleep 5
  local url; url="http://$(K petersen get pod doom-play-house -o jsonpath='{.status.podIP}'):17777/input"
  for i in 1 2 3; do   # the key 8 of her tab, by the way a tab's keys take: a fixed greeting
    [ "$(play_post petersen "$PLAY_TOKEN" "$url" '{"down":["8"]}')" = 204 ] && sleep 0.3 && [ "$(play_post petersen "$PLAY_TOKEN" "$url" '{"up":["8"]}')" = 204 ] || echo "her key did not get through"
    wait_for 20 talked && { ok=0; break; }
  done
  house_log | grep -E "<CHAT> eagle-eye: |\[console\]: robot-" | tail -4 | told host "kubectl logs -n house doom-server   (the game's chat)"
  sleep 30   # kills and deaths go on: what the model says of them has a number nobody told it
  "$MESH" host talk off >/dev/null; wait "$run"; kill "$fake"; o=$(cat "$d/run.log"); printf '%s\n' "$o"
  ! house_log | grep -q "98765" || { echo "a line with an invented number was said"; ok=1; }
  ! { cat "$d/run.log"; house_log; HouseK get pods -o yaml; } | grep -q "lab-talk-key\|127.0.0.1:$port/v1" || { echo "the model's key or address is where it must not be"; ok=1; }
  out_has "talk: off" "$MESH" host talk status || ok=1
  rm -rf "$d"; return "$ok"; }
talked() { house_log | grep -q "\[console\]: robot-a: Hola! Te escucho, buena partida."; }
difficulty() { # #190: the host makes robot-b easier with one verb: only robot-b starts again, its brain says easy, and mesh host bots says so
  say host "a rival that always wins is no fun: the host sets robot-b to easy (it reacts later and aims worse; its health and damage are everybody's)"
  local a0 o j; a0=$(HouseK get pod doom-bot-a -o jsonpath='{.metadata.uid}') || return 1
  if "$MESH" host bot-profile robot-b tactical god >/dev/null 2>&1; then echo "a difficulty that is not one was taken"; return 1; fi
  o=$(env -u HOUSE_BRAIN_B "$MESH" host bot-profile robot-b tactical easy 2>&1); printf '%s\n' "$o" | told host "mesh host bot-profile robot-b tactical easy"
  printf '%s\n' "$o" | grep -q "robot-b starts again with tactical:easy" || return 1
  HouseK wait --for=condition=Ready pod/doom-bot-b --timeout=240s >/dev/null || { echo "robot-b is not Ready again"; return 1; }
  [ "$(HouseK get pod doom-bot-a -o jsonpath='{.metadata.uid}')" = "$a0" ] || { echo "robot-a was restarted too"; return 1; }
  wait_for 90 sees doom-bot-b || { echo "nothing reads robot-b's screen"; return 1; }
  HouseK exec doom-bot-b -- sh -c 'cat /proc/[0-9]*/cmdline 2>/dev/null | tr "\0" " "' | grep -q -- '--profile tactical .*--skill easy' || { echo "robot-b's brain does not run easy"; return 1; }
  j=$(env -u HOUSE_BRAIN_A -u HOUSE_BRAIN_B "$MESH" host bots --json --read-only) && printf '%s' "$j" | python3 -c 'import json,sys
b = {x["robot"]: x for x in json.load(sys.stdin)}["robot-b"]
sys.exit(0 if (b["profile"], b["runs"], b["pod"]) == ("tactical:easy", "tactical:easy", "running") else 1)' || { echo "mesh host bots: $j"; return 1; }; }
detects() { # #134: robot-b looks at its screen with the detector: a small neural network, in its pod, on its CPU. First what it finds in pictures it
  # never learned from (each with what is really on it), then 5 minutes of a match with foes in their own colours: it aims, its time and CPU are shown
  say host "robot-b gets better eyes: a small neural network that finds players, bodies, weapons, items and doors on its screen, whatever their colour"
  local o t0 log c0 c1 T0 T1; o=$(env -u HOUSE_BRAIN_B "$MESH" host bot-profile robot-b detector 2>&1); printf '%s\n' "$o" | told host "mesh host bot-profile robot-b detector"
  printf '%s\n' "$o" | grep -q "robot-b starts again with detector" || return 1
  HouseK wait --for=condition=Ready pod/doom-bot-b --timeout=240s >/dev/null || { echo "robot-b is not Ready again"; return 1; }
  o=$(HouseK exec -i doom-bot-b -- sh -c 'cat >/tmp/held.xz && python3 /usr/local/bin/detector.py check /tmp/held.xz; rm -f /tmp/held.xz' <"$POC/doom/testdata/detector-held.xz" 2>&1)
  printf '%s\n' "$o" | told host "kubectl exec -n house doom-bot-b -- detector.py check   (pictures of matches it never learned from)"
  printf '%s' "$o" | python3 -c 'import json,sys
d = json.loads(sys.stdin.read().strip().splitlines()[-1]); e = d["enemy"]
sys.exit(0 if d["pictures"] >= 20 and e["things"] >= 10 and min(e["precision"], e["recall"]) >= 0.6 and d["cpu_ms"] < 100 else 1)' || { echo "the detector does not see: $o"; return 1; }
  wait_for 90 sees doom-bot-b || { echo "nothing reads robot-b's screen"; return 1; }
  wait_for 90 named b >/dev/null || { echo "robot-b is not in the game"; return 1; }
  local nb; nb=$(named b); t0=$(date -u +%Y-%m-%dT%H:%M:%SZ); T0=$(date +%s)
  c0=$(HouseK exec doom-bot-b -- cat /sys/fs/cgroup/cpu.stat | tr '\n' ' '); sleep 300; nb="$nb,$(named b)"
  c1=$(HouseK exec doom-bot-b -- cat /sys/fs/cgroup/cpu.stat | tr '\n' ' '); T1=$(date +%s)
  log=$(HouseK logs doom-server --since-time="$t0" 2>/dev/null) || { echo "no server log"; return 1; }
  o=$(HouseK exec doom-bot-b -- cat /tmp/perception.json 2>/dev/null) || o='{}'
  local out rc; out=$(printf '%s' "$log" | python3 -c 'import json,sys
sys.path.insert(0, sys.argv[1]); import brains
mind = (json.loads(sys.argv[2] or "{}").get("brain")) or {}
frags, deaths, own, *_ = brains.tally(sys.stdin.read(), sys.argv[3])
a, b = (dict(zip(w[::2], map(int, w[1::2]))) for w in (sys.argv[4].split(), sys.argv[5].split()))
secs = int(sys.argv[6])
cpu, held, aims = (b["usage_usec"] - a["usage_usec"]) / secs / 1000, (b["throttled_usec"] - a["throttled_usec"]) / secs / 1e6, mind.get("aims", 0)
print(f"robot-b on the detector, {secs} s, by the server: {frags} frags, {deaths} deaths, {own} rocket suicides; it aimed {aims} times")
print(f"its pod: {cpu:.0f}m of CPU, throttled {100 * held:.1f}% of the time")
sys.exit(0 if aims > 0 else 1)' "$POC" "$o" "$nb" "$c0" "$c1" $((T1 - T0))); rc=$?
  printf '%s\n' "$out" | told host "the detector in the match (data: a frag is never a condition)"; return $rc; }
plans() { # #138: a language model says what robot-b does next, through the house's gateway and with the robot's own key; here a stand-in in the
  # lighthouse's VM, outside the cluster, that always says "hunt". Then the gateway goes, and the robot plays on
  say host "robot-b gets a strategist: every few seconds a language model says what to do, and its reflexes do it"
  local o i ok=1 fake="http://$LH_DOCKER_IP:18080/v1"
  incus file push -q "$POC/llm_fake.py" emesh-lh/root/llm_fake.py &&
    incus exec emesh-lh -- sh -c "FAKE_SAYS='{\"do\": \"hunt\", \"seconds\": 8}' nohup python3 /root/llm_fake.py $LH_DOCKER_IP 18080 /root/fake.log >/root/fake.out 2>&1 &" || return 1
  "$MESH" host llm provider lab --url "$fake" && "$MESH" host llm model plan lab stand-in --free && "$MESH" host llm on && "$MESH" host llm key robot-b --names plan || return 1
  o=$(env -u HOUSE_BRAIN_B "$MESH" host bot-profile robot-b strategist 2>&1); printf '%s\n' "$o" | told host "mesh host bot-profile robot-b strategist"
  printf '%s\n' "$o" | grep -q "robot-b starts again with strategist" || return 1
  HouseK wait --for=condition=Ready pod/doom-bot-b --timeout=240s >/dev/null && wait_for 90 named b >/dev/null || { echo "robot-b is not in the game"; return 1; }
  hunts() { HouseK exec doom-bot-b -- cat /tmp/seat.json 2>/dev/null | python3 -c 'import json, sys
v = json.load(sys.stdin); sys.exit(0 if "hunt" in ((v["order"] or {}).get("do"), (v["last_order"] or {}).get("do")) else 1)' 2>/dev/null; }
  for i in 1 2 3; do wait_for 60 hunts && { ok=0; break; }; done; [ "$ok" = 0 ] || echo "no order of the model reached robot-b"
  "$MESH" host llm status | told host "mesh host llm status"
  incus exec emesh-lh -- tail -1 /root/fake.log
  # the robot that has no key has no way in either
  ! HouseK get pod doom-bot-a -o yaml | grep -q "llm-robot\|edge-mesh/llm" || { echo "robot-a has what only a strategist needs"; ok=1; }
  "$MESH" host llm down || ok=1; sleep 45      # no gateway, no key: the same pod plays on
  alone() { HouseK exec doom-bot-b -- python3 -c 'import json, time; v = json.load(open("/tmp/seat.json")); raise SystemExit(0 if time.time() - v["at"] < 5 and v["order"] is None else 1)'; }
  wait_for 60 alone || { echo "robot-b does not play on without the gateway"; ok=1; }
  env -u HOUSE_BRAIN_B "$MESH" host bot-profile robot-b detector >/dev/null 2>&1 || ok=1
  HouseK wait --for=condition=Ready pod/doom-bot-b --timeout=240s >/dev/null || ok=1
  return "$ok"; }
where_am_i() { # #177: robot-a's own game says where it stands and faces; its brain puts it on the map: a sector of MAP15, fresh, and moving
  say host "where am I: robot-a's own game says where it stands and faces; its brain finds the room on the map it read from the WAD"
  local o rc=1 i; for i in 1 2; do   # twice: a session may end and the next begin right then (about 17 s without a game)
  o=$(HouseK exec doom-bot-a -- python3 -c 'import json, os, time
seen = []
for _ in range(30):
    w = json.load(open("/tmp/where.json")); w["age"] = round(time.time() - os.stat("/tmp/where.json").st_mtime, 1); seen.append(w); time.sleep(1)
print("last:", json.dumps(w)); places = {(s["x"], s["y"]) for s in seen}
sectors, oldest = {s["sector"] for s in seen}, max(s["age"] for s in seen)
print(f"30 s: {len(places)} places, {len(sectors)} sectors, the oldest reading {oldest} s")
ok = len(places) > 3 and None not in sectors and oldest < 4
raise SystemExit(0 if ok else 1)' 2>&1) && { rc=0; break; }; sleep 20; done
  printf '%s\n' "$o" | told host "kubectl exec -n house doom-bot-a -- /tmp/where.json, once a second for 30 s"; return $rc; }
team_match() { # #133: the house's match becomes a team match: robot-a and robot-b (team) are blue against robot-c and robot-d (tactical), friendly
  # fire on, for 5 minutes. The server's own obituaries judge: of all that robot-a and robot-b kill,
  # few are a teammate: at most a quarter, or two. Not none: a teammate hidden behind the foe is nobody to them (8 matches: 13 of 226; docs/ROBOT-BRAINS.md).
  # Frags are data, and so are the shots held for a teammate: a match may never put one in the line (v0.14's did not). Then a deathmatch again
  say host "a team match: robot-a and robot-b on one side, telling friend from foe by what they see and talking on the game's team chat; friendly fire is on"
  local o r t0 log a b out rc
  "$MESH" host house mode team | told host "mesh host house mode team"
  "$MESH" host house stop >/dev/null || return 1
  o=$(env -u HOUSE_BRAIN_RED HOUSE_BRAIN_A=team HOUSE_BRAIN_B=team "$MESH" host house start 2>&1); printf '%s\n' "$o" | told host "mesh host house start"
  printf '%s\n' "$o" | grep -q "a team match" || return 1
  for r in "robot-a joined the game on the BLUE" "robot-b joined the game on the BLUE" "robot-c joined the game on the RED" "robot-d joined the game on the RED"; do
    wait_for 240 house_says "$r" || { echo "not seen in the server's log: $r"; HouseK get pods; return 1; }; done
  local names=() i=0; for r in a b c d; do wait_for 90 named "$r" >/dev/null || { echo "robot-$r is not in the game"; return 1; }; names+=("$(named "$r")"); done
  t0=$(date -u +%Y-%m-%dT%H:%M:%SZ); sleep 300
  for r in a b c d; do names[i]="${names[i]},$(named "$r")"; i=$((i+1)); done   # #196: a session that ended meanwhile may have another name
  log=$(HouseK logs doom-server --since-time="$t0" 2>/dev/null) || { echo "no server log"; return 1; }
  a=$(HouseK exec doom-bot-a -- cat /tmp/perception.json 2>/dev/null) || a='{}'; b=$(HouseK exec doom-bot-b -- cat /tmp/perception.json 2>/dev/null) || b='{}'
  out=$(printf '%s' "$log" | python3 -c 'import json,sys
sys.path.insert(0, sys.argv[1]); import brains
log = sys.stdin.read(); minds = [json.loads(x or "{}").get("brain") or {} for x in sys.argv[2:4]]
rows = [(n.split(",")[0], *(brains.tally(log, n)[i] for i in (0, 1, 3))) for n in sys.argv[4:8]]
for r, f, d, t in rows: print(f"{r}: {f} frags, {d} deaths, {t} teammates killed")
s = {k: sum(m.get(k, 0) for m in minds) for k in ("aims", "searches", "spared", "follows", "calls", "heard")}
print("robot-a and robot-b, the brain itself: " + ", ".join(f"{v} {k}" for k, v in s.items()))
mates, foes = rows[0][3] + rows[1][3], rows[0][1] + rows[1][1]
sys.exit(0 if mates <= max(2, (foes + mates) // 4) and s["aims"] > 0 and s["calls"] > 0 and s["heard"] > 0 else 1)' "$POC" "$a" "$b" "${names[@]}"); rc=$?
  printf '%s\n' "$out" | told host "the team match, judged by the server's own obituaries (never an input to a brain)"
  "$MESH" host house mode dm >/dev/null && "$MESH" host house stop >/dev/null && "$MESH" host house start >/dev/null || return 1
  [ -z "$(HouseK get pod doom-bot-c doom-bot-d --ignore-not-found -o name)" ] || { echo "the other side's robots stayed in the deathmatch"; return 1; }
  return $rc; }
map_graph() { # #131: inside robot-a's own pod (the image's FreeDM, the file every player has), MAP15 as a graph: its things, doors, the
  # navigation graph between sectors, every deathmatch start reachable from the first, an A* path to the rocket launcher
  say host "the map as a graph, read from the WAD inside the robot's own pod: items, doors, which sectors a player can cross, A* paths"
  local o j; o=$(HouseK exec doom-bot-a -- python3 /usr/local/bin/wadmap.py summary 2>&1) || { echo "$o"; return 1; }
  printf '%s\n' "$o" | told host "kubectl exec -n house doom-bot-a -- wadmap.py summary"
  j=$(HouseK exec doom-bot-a -- python3 /usr/local/bin/wadmap.py summary --json) && printf '%s' "$j" | python3 -c 'import json,sys
s = json.load(sys.stdin)
sys.exit(0 if s["map"] == "MAP15" and s["deathmatch_starts"] == 8 and s["starts_reachable_from_the_first"] == 8 and
         "rocket launcher" in s["weapons"] and s["things"] > 0 and s["graph_edges"] > 0 else 1)' || { echo "summary: $j"; return 1; }
  o=$(HouseK exec doom-bot-a -- python3 /usr/local/bin/wadmap.py path --from 1224,264 --to 96,480 2>&1) || { echo "$o"; return 1; }
  printf '%s\n' "$o" | told host "kubectl exec -n house doom-bot-a -- wadmap.py path --from 1224,264 --to 96,480   (a start to the rocket launcher)"; }
house_up() { # LV08: house is the host's like watch-host (own node, never the control plane, no credential); its match runs there
  say host "the house match: the host's own Doom game on its own machine, two robots in it, and a spectator for each. This is what the live page shows"
  out_has "house: namespace house ready" show host "mesh host house init" "$MESH" host house init &&
  [ "$(k get namespace house -o jsonpath='{.metadata.labels.edge-mesh/house}')" = host ] &&
  [ -z "$(k get roles,rolebindings -n house -o name)" ] && [ "$(k get serviceaccounts -n house -o name)" = serviceaccount/default ] || return 1
  out_has "house: the match runs" show host "mesh host house start" "$MESH" host house start || return 1
  # #143: start makes only what is missing, so again is safe; on a machine smaller than the house's quota it says so, and starts anyway
  local cap; cap=$("$MESH" host house start | grep "house: its quota") || cap="(nothing: the quota fits this machine)"
  echo "what house start tells the host about its machine: $cap"
  local p; for p in doom-server doom-bot-a doom-bot-b doom-watch-house doom-watch-house-b; do
    HouseK wait --for=condition=Ready "pod/$p" --timeout=240s >/dev/null || { echo "$p is not Ready"; return 1; }
    [ "$(HouseK get pod "$p" -o jsonpath='{.spec.nodeName}')" = "$OWN" ] || { echo "$p is not on $OWN"; return 1; }
  done
  # two frames 2 s apart that differ: the view moves (right after joining, a spectator may still show one still picture: tried for 60 s)
  house_moves() { "$MESH" host house frame >"$OUTD/house1.jpg" 2>/dev/null && sleep 2 && "$MESH" host house frame >"$OUTD/house2.jpg" 2>/dev/null &&
    ! cmp -s "$OUTD/house1.jpg" "$OUTD/house2.jpg"; }
  wait_for 120 house_joined robot-a && wait_for 120 house_joined robot-b && wait_for 60 house_moves ||
    { echo "house frames: $(wc -c <"$OUTD/house1.jpg" 2>/dev/null) and $(wc -c <"$OUTD/house2.jpg" 2>/dev/null) bytes, never different"; return 1; }
  echo "house frames: $(wc -c <"$OUTD/house1.jpg") and $(wc -c <"$OUTD/house2.jpg") bytes"
  # #120: a second spectator follows robot-b under its own in-game name (watch-host-b), and Odamex says whom it follows
  wait_for 60 sh -c "\"$MESH\" host house frame b >\"$OUTD/houseb.jpg\" 2>/dev/null" && ! cmp -s "$OUTD/houseb.jpg" "$OUTD/house2.jpg" &&
    house_log | grep -q "watch-host-b has connected" && ! house_log | grep -q "watch-host2 \|watch-host-b2 " || return 1
  # its player's status bar is on its screen: Odamex saying "Following player" is not enough, nor a view that changes. At an upgrade one of
  # two said so and stayed on a fixed spot, where a lamp blinks
  follows() { HouseK exec "$1" -- python3 /usr/local/bin/perception.py frame --display :99 2>/dev/null | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin)["statusbar"] else 1)' 2>/dev/null; }
  # settled <pod> <robot> <its own name>: this connection follows the robot, the server announced it, and no join since asks for another
  # (a spectator connects again when its robot first joins, which can take several tries: its log starts anew each time)
  settled() { HouseK exec "$1" -- cat /tmp/.odamex/odamex.log 2>/dev/null | awk -v f="Following player '$2'" -v j="$2 joined the game" -v c="$3 has connected" \
    'index($0, f) == 1 {ok=1; seen=0} index($0, c) == 1 {seen=1} index($0, j) == 1 {ok=0} END{exit !(ok && seen)}' && follows "$1"; }
  wait_for 150 settled doom-watch-house robot-a watch-host || { echo "doom-watch-house does not follow robot-a: a fixed spot"; return 1; }
  wait_for 150 settled doom-watch-house-b robot-b watch-host-b || { echo "doom-watch-house-b does not follow robot-b: a fixed spot"; return 1; }
  # #120: robot-a leaves and joins again (as it does every 10 minutes); the spectator follows it again, its frames keep changing
  # Removing the pod does not take robot-a out of the game at once: the server holds a silent client for 65 s (odasrv 12.3.0), and a
  # robot that connects meanwhile is renamed robot-a2. So the new robot starts once the server said robot-a timed out.
  local joins conns again; again=$(HouseK logs doom-watch-house 2>/dev/null | grep -c "connecting again to follow"); joins=$(house_log | grep -c "robot-a joined the game"); conns=$(house_log | grep -c "watch-host has connected")
  gone() { house_log | grep -q "robot-a timed out\|robot-a disconnected"; }
  rejoined() { [ "$(house_log | grep -c "robot-a joined the game")" -gt "$joins" ]; }
  refollowed() { [ "$(HouseK logs doom-watch-house 2>/dev/null | grep -c "robot-a joined the game; connecting again to follow")" -gt "$again" ] &&
    [ "$(house_log | grep -c "watch-host has connected")" -gt "$conns" ]; }
  HouseK delete pod doom-bot-a --wait=true --timeout=90s >/dev/null && wait_for 120 gone && "$MESH" host house start >/dev/null &&
    wait_for 180 rejoined && ! house_log | grep -q "robot-a2" && wait_for 90 refollowed && wait_for 150 settled doom-watch-house robot-a watch-host && "$MESH" host house frame >"$OUTD/house3.jpg" && sleep 2 &&
    "$MESH" host house frame >"$OUTD/house4.jpg" && ! cmp -s "$OUTD/house3.jpg" "$OUTD/house4.jpg" &&
    [ "$(HouseK get pod doom-watch-house -o jsonpath='{.status.containerStatuses[0].restartCount}')" = 0 ] &&
    echo "robot-a joined again: the spectator connected again and follows it, without a restart; its frames change" || return 1
  show host "mesh host house status" "$MESH" host house status; }
LIVE_PORT=18094; LIVE="http://127.0.0.1:$LIVE_PORT"; LIVE_PID=""
live_cleanup() { "$MESH" host live on >/dev/null 2>&1; [ -z "${AUTO_PID:-}" ] || { kill "$AUTO_PID" 2>/dev/null; wait "$AUTO_PID" 2>/dev/null; AUTO_PID=""; }; "$MESH" host live stop >/dev/null 2>&1; [ -z "$LIVE_PID" ] || { kill "$LIVE_PID" 2>/dev/null; wait "$LIVE_PID" 2>/dev/null; }; LIVE_PID=""; }
live_get() { python3 -c 'import sys,urllib.request,urllib.error
try: r=urllib.request.urlopen(sys.argv[1],timeout=5); sys.stdout.buffer.write(r.read())
except urllib.error.HTTPError as e: sys.exit(e.code % 256 or 1)
except Exception: sys.exit(1)' "$LIVE$1"; }
live_is() { live_get /api/v1/live | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin)["live"] is (sys.argv[1] == "on") else 1)' "$1"; }
live_views() { live_get /api/v1/live | python3 -c 'import json,sys; print(" ".join("%s:%s" % (x["view"], x["name"]) for x in json.load(sys.stdin)["views"]))'; }
views_ab() { [ "$(live_views)" = "0:robot-a 1:robot-b" ]; }
views_is() { [ "$(live_views)" = "$1" ]; }
no_player_views() { [ -z "$(HouseK get pod doom-watch-house-c doom-watch-house-d --ignore-not-found -o name)" ]; }
live_players() { live_get /api/v1/live | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin)["players"] == int(sys.argv[1]) else 1)' "$1"; }
live_on() { # L3/L4: a page server here (as on the public server, without Caddy) and the streamer, outbound only, with its own token
  local d="$STATE/livepage"; mkdir -p "$d" "$STATE/page"
  (umask 077; python3 -c 'import secrets; print(secrets.token_urlsafe(32))' >"$STATE/page/stream.token")
  python3 -c 'import sys; sys.stdout.write(open(sys.argv[1]).read().strip())' "$STATE/page/stream.token" | sha256sum | cut -d' ' -f1 |
    python3 "$POC/page/page.py" set-stream-hash --state "$d" >/dev/null || return 1
  python3 "$POC/page/page.py" serve --state "$d" --listen "127.0.0.1:$LIVE_PORT" >"$d/page.log" 2>&1 & LIVE_PID=$!
  trap live_cleanup EXIT   # a failed run leaves no page server or streamer behind for the next one
  wait_for 20 live_get /api/v1/live >/dev/null || return 1
  say host "the streamer pushes the house's frames to the public page; the page keeps the last one, in memory, and anyone can watch"
  out_has "live: the streamer started" show host "mesh host live start --url https://<the public page>" "$MESH" host live start --url "$LIVE" &&
  wait_for 60 live_is on && live_get /api/v1/live/frame >"$OUTD/live1.jpg" && sleep 2 && live_get /api/v1/live/frame >"$OUTD/live2.jpg" || return 1
  echo "the page's frames: $(wc -c <"$OUTD/live1.jpg") and $(wc -c <"$OUTD/live2.jpg") bytes; /live: $(live_get /live | grep -c 'This match is broadcast') broadcast notice"
  ! cmp -s "$OUTD/live1.jpg" "$OUTD/live2.jpg" && live_get /live | grep -q 'This match is broadcast' && live_players 0 &&
  # #120: one view per house spectator, each named by the in-game name of the player it follows, each with its own picture
  wait_for 30 views_ab || { echo "views: $(live_views)"; return 1; }
  live_get "/api/v1/live/frame?view=1" >"$OUTD/live-b.jpg" && ! cmp -s "$OUTD/live-b.jpg" "$OUTD/live2.jpg" &&
  echo "the page's views: $(live_views)" &&
  # LV05: the only spectators the streamer reads are the house's (its kubectl execs go into house/doom-watch-house and -b)
  pgrep -af 'exec -i -n house doom-watch-house ' >/dev/null && pgrep -af 'exec -i -n house doom-watch-house-b ' >/dev/null &&
  ! pgrep -af 'exec -i -n (play-|watch-host)' >/dev/null &&
  # LV03: no picture on the page's disk (a JPEG's JFIF or Exif header anywhere under its state directory)
  python3 -c 'import pathlib,sys; sys.exit(any(b"JFIF" in f.read_bytes() or b"Exif" in f.read_bytes() for f in pathlib.Path(sys.argv[1]).rglob("*") if f.is_file()))' "$d"; }
drive_page() { # #122: a visitor of the page: open? | drive <stop-file>: claim robot-a, hold fire+up until the stop file exists, then let go
  python3 - "$LIVE" "$@" <<'PYEOF'
import hashlib, http.client, json, os, sys, time, urllib.parse
u = urllib.parse.urlsplit(sys.argv[1]); what = sys.argv[2]
def call(method, path, body=None, cookie=None):
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=20)
    h = {"Content-Type": "application/json"} if body is not None else {}
    if cookie:
        h["Cookie"] = cookie
    c.request(method, path, None if body is None else json.dumps(body), h)
    r = c.getresponse(); data = r.read(); c.close()
    return r.status, r.getheader("Set-Cookie") or "", json.loads(data) if data else None
def claim(robot):
    _, _, ch = call("GET", "/api/v1/challenge"); n = 0
    while int.from_bytes(hashlib.sha256(f"{ch['challenge']}:{n}".encode()).digest(), "big") >> (256 - ch["difficulty"]):
        n += 1
    return call("POST", "/api/v1/live/drive", {"robot": robot, "challenge": ch["challenge"], "nonce": str(n)})
if what == "open":
    sys.exit(0 if call("GET", "/api/v1/live/drive")[2]["open"] else 1)
stop = sys.argv[3]
code, ck, body = claim("robot-a")
if code != 201:
    sys.exit(f"claim robot-a: {code} {body}")
cookie, flags = ck.split(";")[0], {x.strip() for x in ck.split(";")[1:]}
print(f"a visitor drives robot-a: {body['session']['left']} s of lease; cookie flags: {', '.join(sorted(flags))}", flush=True)
if not {"HttpOnly", "Secure", "SameSite=Strict", "Path=/api/v1/live/drive"} <= flags:
    sys.exit("the session cookie lacks a flag")
code2, _, b2 = claim("robot-b")
bad = call("POST", "/api/v1/live/drive/keys", {"hold": ["say hello"]}, cookie)[0]
print(f"a second robot from the same address: {code2} {b2['error']}; a key not in the list: {bad}", flush=True)
if (code2, b2["error"], bad) != (409, "one-each", 400):
    sys.exit(1)
end = time.time() + 90
while not os.path.exists(stop) and time.time() < end:   # held, sent again every half second as the browser does every second
    call("POST", "/api/v1/live/drive/keys", {"hold": ["fire", "up"]}, cookie); time.sleep(0.5)
rel = call("POST", "/api/v1/live/drive/release", {}, cookie)[0]          # while the keys are fresh: the release itself ends it
busy = call("GET", "/api/v1/live/drive")[2]["busy"]
print(f"let go: release {rel}, robots driven now: {busy or 'none'}", flush=True)
sys.exit(0 if rel == 204 and busy == [] and os.path.exists(stop) else 1)
PYEOF
}
robot_holds() { [ "$(HouseK exec doom-bot-a -- cat /tmp/drive 2>/dev/null)" = "$1" ]; }
drive() { # LV15-LV19 (#122): with the house open and on the air, a visitor drives robot-a from the page; the keys reach only that robot
  say host "a visitor of the live page takes robot-a and drives it: the page gives keys held now, from a fixed list; the host's streamer pulls them and hands them to the robot"
  local r stop="$OUTD/drive.stop" out="$OUTD/drive.out" pid rc
  for r in a b; do HouseK exec "doom-bot-$r" -- rm -f /tmp/drive || { echo "doom-bot-$r: exec failed"; return 1; }; done   # nothing left from before
  wait_for 60 drive_page open || { echo "driving is not open (house open, on the air)"; return 1; }
  say player "a visitor of /live (not a player, nothing installed) solves the page's puzzle and drives robot-a with the arrow keys and fire; a second robot and a key not in the list are refused"
  rm -f "$stop"; drive_page drive "$stop" >"$out" 2>&1 & pid=$!
  wait_for 60 robot_holds '{"hold": ["fire", "up"]}'; rc=$?
  [ "$rc" = 0 ] && HouseK exec doom-bot-a -- cat /tmp/drive | told host "kubectl exec -n house doom-bot-a -- cat /tmp/drive   (what the streamer handed robot-a)"
  r=$(HouseK exec doom-bot-b -- sh -c 'cat /tmp/drive 2>/dev/null; echo end') || { echo "doom-bot-b: exec failed"; rc=1; }
  [ "$r" = end ] || { echo "robot-b got keys: $r"; rc=1; }
  touch "$stop"; wait "$pid" || rc=1
  told player "a visitor of /live, from its browser: POST /api/v1/live/drive (a puzzle), /keys {hold: [fire, up]}, /release" <"$out"
  [ "$rc" = 0 ] && wait_for 10 robot_holds '{"hold": []}' && echo "robot-a holds nothing: its brain plays again"; }
house_offer() { # L8 (LV09): open, the house offers a party to every player; nothing opens until one accepts; petersen accepts and plays it
  say host "the host opens the house: every player is offered a party with it, and told it is broadcast"
  out_has "house: open" show host "mesh host house open" "$MESH" host house open && tick >/dev/null &&
  out_has "waiting for petersen to accept" "$MESH" host party list && [ -z "$(k get networkpolicies -n house -l edge-mesh/party -o name)" ] || return 1
  say player "petersen chooses to play in the house match (broadcast): she accepts the house's party under a nickname of hers (#120)"
  # without a nickname, or with her own player name, the house is not accepted: the broadcast never carries the player name
  local o rc; for bad in "" "--nick petersen"; do                                 # refused by the CLI itself: exit 2 and its reason
    rc=0; o=$(P petersen party accept house $bad 2>&1) || rc=$?
    [ "$rc" = 2 ] && printf '%s' "$o" | grep -q "not your player name" || { echo "accept house ${bad:-without a nickname}: rc=$rc $o"; return 1; }
  done
  [ -z "$(K petersen get configmap party-house --ignore-not-found -o name)" ] || { echo "the house was accepted without a nickname"; return 1; }
  out_has "as eagle-eye: your nickname and a view through your eyes are shown there" show player "sudo edge-mesh party accept house --nick eagle-eye" \
    P petersen party accept house --nick eagle-eye && tick >/dev/null &&
  out_has "active" sh -c "\"$MESH\" host party list | awk '\$1 == \"petersen\" && \$2 == \"house\"'" || return 1
  PLAY_TOKEN=$(python3 -c 'import secrets; print(secrets.token_hex(32))') || return 1
  K petersen delete pod doom-play-romero --ignore-not-found --wait=true >/dev/null
  # what her console's Play does (poc/console/player.py): the game client plays under the nickname her consent recorded
  local nick; nick=$(K petersen get configmap party-house -o jsonpath='{.data.nick}') && [ "$nick" = eagle-eye ] || return 1
  WATCH_TOKEN="$PLAY_TOKEN" "$POC/doom/pod.sh" player "$DOOM_IMG" house "$nick" | K petersen apply -f - >/dev/null &&
  K petersen wait --for=condition=Ready pod/doom-play-house --timeout=240s && wait_for 120 house_joined eagle-eye &&
  ! house_log | grep -q "petersen" || { echo "the house's server saw the player name"; return 1; }
  # #120: the tick gives each player in the house a view through their eyes, named by their nickname (views 2 and 3)
  tick >/dev/null && HouseK wait --for=condition=Ready pod/doom-watch-house-c --timeout=180s &&
  [ "$(HouseK get pod doom-watch-house-c -o jsonpath='{.spec.containers[0].command[3]}')" = eagle-eye ] && wait_for 90 views_is "0:robot-a 1:robot-b 2:eagle-eye" || return 1
  say player "carmack joins the house too: the host refuses a nickname already taken, then he plays as rocket"
  out_has "as eagle-eye" P carmack party accept house --nick eagle-eye && tick >/dev/null &&
  out_has "the nickname eagle-eye is taken" "$MESH" host party list || return 1
  out_has "as rocket" P carmack party accept house --nick rocket && tick >/dev/null &&
  out_has "active" sh -c "\"$MESH\" host party list | awk '\$1 == \"carmack\" && \$2 == \"house\"'" || return 1
  K carmack delete pods --all --wait=true >/dev/null   # his robot (DM10) and his spectator (DM12): his quota holds one game client more
  WATCH_TOKEN="$PLAY_TOKEN" "$POC/doom/pod.sh" player "$DOOM_IMG" house rocket | K carmack apply -f - >/dev/null &&
  K carmack wait --for=condition=Ready pod/doom-play-house --timeout=240s && wait_for 120 house_joined rocket && tick >/dev/null &&
  HouseK wait --for=condition=Ready pod/doom-watch-house-d --timeout=180s && wait_for 90 views_is "0:robot-a 1:robot-b 2:eagle-eye 3:rocket" &&
  echo "the page's views: $(live_views)" || return 1
  # romero never accepted the house: no view of him, and no player name anywhere on the page
  ! live_get /api/v1/live | grep -Eq "romero|petersen|carmack" || { echo "the page carries a player name"; return 1; }
  say player "carmack starts a client of his own under petersen's nickname: the host closes his house party at the next tick (#148)"
  K carmack delete pod doom-play-house --wait=true >/dev/null &&
  WATCH_TOKEN="$PLAY_TOKEN" "$POC/doom/pod.sh" player "$DOOM_IMG" house eagle-eye | K carmack apply -f - >/dev/null &&
  K carmack wait --for=condition=Ready pod/doom-play-house --timeout=240s && wait_for 120 house_joined eagle-eye2 || return 1
  out_has "carmack -> house: closed: you played in the house match as eagle-eye2, not as your nickname rocket" show host "mesh host auto --once" tick &&
  [ -z "$(K carmack get configmap party-house --ignore-not-found -o name)" ] && wait_for 30 house_kicked eagle-eye2 &&
  wait_for 90 views_is "0:robot-a 1:robot-b 2:eagle-eye" &&
  K carmack delete pod doom-play-house --ignore-not-found --wait=false >/dev/null || return 1
  show host "kubectl get pods -n house" HouseK get pods
  [ "$(K petersen get pod doom-play-house -o jsonpath='{.spec.nodeName}')" = petersen ] && wait_for 40 live_players 1 &&
  show host "kubectl exec -n house doom-server -- grep 'joined the game' /tmp/server.log" HouseK exec doom-server -- grep 'joined the game' /tmp/server.log; }
house_close() { # close withdraws the offers and closes the parties; panic takes the page offline (LV06); the streamer and the house go
  out_has "house: closed" show host "mesh host house close" "$MESH" host house close &&
  [ -z "$(k get configmaps -n house -l edge-mesh/party-consent -o name)" ] && [ -z "$(k get networkpolicies -n house -l edge-mesh/party -o name)" ] &&
  wait_for 40 live_players 0 && wait_for 60 no_player_views && wait_for 60 views_ab && echo "closed: the players' views are off (#120)" || return 1
  say host "panic: the house's broadcast stops at once with everything else"
  "$MESH" host panic >/dev/null && wait_for 40 live_is off && ! live_get /api/v1/live/frame >/dev/null && echo "panic: the page says offline" &&
  "$MESH" host panic --clear >/dev/null && wait_for 40 live_is on && echo "panic cleared: on the air again" || return 1
  # panic expelled every player, and an expelled player's VM is deleted (lib.sh): her game client may be gone with it already
  K petersen delete pod doom-play-house --ignore-not-found --wait=false >/dev/null 2>&1 || true; }

console_api() { # console_api <address> <token file> <METHOD> <path> [json body]: one call to the console daemon's web API, as a bot makes it
  python3 - "$@" <<'PY'
import sys, urllib.request, urllib.error
web, tf, method, path = sys.argv[1:5]
body = sys.argv[5].encode() if len(sys.argv) > 5 and sys.argv[5] else None
req = urllib.request.Request(f"http://{web}/api/v1/{path}", data=body, method=method,
                             headers={"Authorization": "Bearer " + open(tf).read().strip(), "Content-Type": "application/json"})
try:
    with urllib.request.urlopen(req, timeout=60) as r:
        print(r.status, r.read().decode())
except urllib.error.HTTPError as e:
    print(e.code, e.read().decode()); sys.exit(1)
PY
}

expiries_seen() { # #162: what expires and when, soonest first; the ticks of this run warned about hostpc's 2-hour certificate exactly once
  say host "what expires and when: the mesh's CAs, every node's certificate and every lease, soonest first; the tick warns a day ahead, once"
  local o j n; o=$("$MESH" host expiries 2>&1) || { echo "$o"; return 1; }
  printf '%s\n' "$o" | told host "mesh host expiries"
  printf '%s\n' "$o" | grep -qE "^node +$OWN +[0-9T:Z-]+ +[0-9]{1,2}h[0-9]{2}m$" || { echo "$OWN's certificate is not listed with under a day left"; return 1; }
  printf '%s\n' "$o" | grep -qE "^ca +persistent " && printf '%s\n' "$o" | grep -qE "^ca +pool " && printf '%s\n' "$o" | grep -qE "^node +lh " && printf '%s\n' "$o" | grep -qE "^node +cp " || {
    echo "the CA, the lighthouse or the control plane is missing"; return 1; }
  j=$("$MESH" host expiries --json --read-only) && printf '%s' "$j" | python3 -c 'import json,sys
rows = json.load(sys.stdin); ends = [r["end"] for r in rows]
sys.exit(0 if ends == sorted(ends) and {"ca", "node"} <= {r["kind"] for r in rows} else 1)' || { echo "the JSON is not soonest first, or lacks a kind"; return 1; }
  # once per end: its 2-hour certificate, and once more after DM43 renewed it (a new end); never twice for the same end
  n=$(grep -c "\"$OWN's mesh certificate expires at" "$ADM/events.jsonl" 2>/dev/null)
  ends=$(grep -o "\"$OWN's mesh certificate expires at [0-9TZ:-]*" "$ADM/events.jsonl" | sort -u | grep -c .)
  grep "\"$OWN's mesh certificate expires at" "$ADM/events.jsonl" | python3 -c 'import json,sys; [print(json.loads(l)["summary"]) for l in sys.stdin]' |
    told host "the admission events: the tick's warnings (events.jsonl)"
  [ "$n" -ge 1 ] && [ "$n" = "$ends" ] || { echo "the ticks warned about $OWN's certificate $n times for $ends ends"; return 1; }
  ! grep -qE "the mesh's (persistent|pool) CA" "$ADM/events.jsonl" || { echo "a CA a year from its end was warned about"; return 1; }; }
panel_real() { # #119: the panel's numbers come from the running cluster, counts and states only; a profile's `off` only takes fields away
  local out cfg="$STATE/panel-test.yaml"
  say host "the panel: what the proofs of concept under the game are doing now, read from the cluster (docs/PANEL.md)"
  # a kubelet with no measure yet leaves the CPU and memory in use out (never a guess): asked again for up to a minute, then it fails below
  for _ in 1 2 3 4 5 6; do
    out=$("$MESH" host panel --json) || { echo "mesh host panel failed: $out"; return 1; }
    ! printf '%s' "$out" | grep -q '"cpu_used_millicores"' || break
    echo "a node has no CPU measure yet"; sleep 10
  done
  CNI="$CNI" python3 - "$out" "$POC/page" <<'PY' || return 1
import json, os, sys
sys.path.insert(0, sys.argv[2])
import panelspec
p = json.loads(sys.argv[1])
f = p["fields"]
assert p["up"] is True and p["publish"] is False, p   # the repository's config publishes nothing
assert set(f) <= set(panelspec.FIELDS) and panelspec.valid(f), f
assert all(isinstance(v, (int, bool)) for v in f.values()), "numbers and yes/no only: no string can carry a name"
assert f["nodes_total"] >= 2 and 1 <= f["nodes_ready"] <= f["nodes_total"], f
assert 0 < f["cpu_used_millicores"] <= f["cpu_total_millicores"] and 0 < f["memory_used_mib"] <= f["memory_total_mib"], f   # the kubelets' own measure
assert f["house_open"] is False, f   # DM38 took the house down
if os.environ["CNI"] == "cilium":
    assert f["wireguard"] is True, f   # poc/cilium.sh turns WireGuard on
print("panel: " + ", ".join(f"{k} {v}" for k, v in sorted(f.items())))
PY
  ! printf '%s' "$out" | grep -qiE 'romero|carmack|petersen|hostpc|10\.[0-9]+\.' || { echo "a name or an address in the panel"; return 1; }
  printf 'profile: self-hosted\noff: [cpu_used_millicores, memory_used_mib]\npublish: no\n' >"$cfg"
  out=$(PANEL_CONFIG="$cfg" "$MESH" host panel --json) && ! printf '%s' "$out" | grep -q '"cpu_used_millicores"' &&
    printf '%s' "$out" | grep -q '"profile": "self-hosted"' || { echo "off did not narrow: $out"; return 1; }
  printf 'profile: public\noff: [player_names]\n' >"$cfg"
  ! PANEL_CONFIG="$cfg" "$MESH" host panel --json >/dev/null 2>&1 || { echo "a field that does not exist was accepted"; return 1; }
  rm -f "$cfg"
  echo "panel: real numbers from the cluster, no name; a profile narrows it and an unknown field is refused"
}
live_auto() { # #119: on the air whenever the cluster is up, nobody starting it; the host's bots switch it through the console's API
  local web="127.0.0.1:${DOOM_WEB_PORT:-18093}" tf="$STATE/house/web.token" pid out id i
  say host "the live page on its own: live auto keeps the house match on the air whenever the cluster is up, with nobody starting it"
  out_has "live: the streamer stopped" "$MESH" host live stop && wait_for 20 live_is off || return 1
  LIVE_AUTO_CHECK=5 setsid "$MESH" host live auto --url "$LIVE" >>"$STATE/house/auto.log" 2>&1 </dev/null & AUTO_PID=$!
  wait_for 90 live_is on && echo "live auto: on the air, the streamer started by it" || return 1
  bot_back() { [ "$(HouseK get pod doom-bot-b -o jsonpath='{.status.phase}' 2>/dev/null)" = Running ]; }
  HouseK delete pod doom-bot-b --wait=true --timeout=90s >/dev/null && wait_for 180 bot_back &&
    echo "a robot's pod was removed: live auto started what was missing of the house" || return 1
  kill "$(cat "$STATE/house/streamer.pid")" && wait_for 30 live_is off && wait_for 90 live_is on &&
    echo "the streamer died: live auto started it again" || return 1
  say host "#152: live auto also syncs the players' views, with no tick typed: a view nobody accepted goes within a check"
  ghost_gone() { [ -z "$(HouseK get pod doom-watch-house-c --ignore-not-found -o name)" ] && grep -q "house: ghost left the house match" "$STATE/house/auto.log"; }
  ev() { cat "$STATE/admission/events.jsonl" 2>/dev/null | grep -cE '"type": *"(expelled|approved)"'; }   # admission's own record of every expel
  local ev0; ev0=$(ev)
  WATCH_TOKEN="$(cat "$STATE/house/spectator.token")" "$POC/doom/pod.sh" watcher "$(HouseK get pod doom-watch-house -o jsonpath='{.spec.containers[0].image}')" house host-c ghost c |
    HouseK apply -f - >/dev/null && wait_for 60 ghost_gone && [ "$(ev)" = "$ev0" ] &&
    echo "a player's view that nobody accepted was removed by live auto's sync, and it expelled nobody" || return 1
  say host "the host's bot switches the live page through the console's API: off is off the air, not down"
  "$MESH" host console --web "$web" >>"$LOG" 2>&1 & pid=$!
  wait_for 30 python3 -c "import socket; socket.create_connection(('${web%:*}', ${web##*:}), 2)" &&
    (umask 077; "$MESH" host console url --web "$web" | grep -o '#t=[A-Za-z0-9_-]*' | cut -c4- >"$tf") && [ -s "$tf" ] || { kill "$pid"; wait "$pid" 2>/dev/null; return 1; }
  out=$(console_api "$web" "$tf" POST actions/live-off '{"args": {}}') && id=$(echo "$out" | sed -n 's/.*"id": "\([0-9a-f]\{16\}\)".*/\1/p') &&
    for i in $(seq 30); do out=$(console_api "$web" "$tf" GET "jobs/$id" "") && case "$out" in *'"state": "done"'*) break ;; esac; sleep 1; done &&
    case "$out" in *'"state": "done"'*) ;; *) echo "live-off: $out"; false ;; esac && wait_for 30 live_is off &&
    console_api "$web" "$tf" GET live "" | sed '1s/^[0-9]* //' | python3 -c 'import json, sys; sys.exit(json.load(sys.stdin) != {"switch": "off", "streaming": False})' && sleep 15 && ! live_is on &&
    HouseK get pod doom-server doom-bot-a doom-bot-b doom-watch-house >/dev/null &&
    echo "live-off through the API: the page is offline and stays so; the house match keeps running" || { kill "$pid"; wait "$pid" 2>/dev/null; return 1; }
  out=$(console_api "$web" "$tf" POST actions/live-on '{"args": {}}') && case "$out" in 200*'"will"'*) ;; *) echo "live-on: $out"; false ;; esac &&
    tok=$(echo "$out" | sed -n 's/.*"confirm": "\([^"]*\)".*/\1/p') &&
    console_api "$web" "$tf" POST actions/live-on "{\"args\": {}, \"confirm\": \"$tok\"}" | grep -q '^202' && wait_for 90 live_is on &&
    console_api "$web" "$tf" GET audit "" | grep -q 'live-on' &&
    echo "live-on through the API: a plan, a confirmation, on the air again; both in the audit log" || { kill "$pid"; wait "$pid" 2>/dev/null; return 1; }
  kill "$pid"; wait "$pid" 2>/dev/null; rm -f "$tf"
  kill "$AUTO_PID" && wait "$AUTO_PID" 2>/dev/null; AUTO_PID=""
  wait_for 30 live_is off && echo "live auto stopped: the page says offline" || return 1
  live_cleanup
  out_has "house: removed" "$MESH" host house down && [ -z "$(k get namespace house --ignore-not-found -o name)" ]; }

if [ -n "${UNTIL:-}" ]; then   # stop after that step, the VMs kept: what runs then is left running
  [[ "$UNTIL" =~ ^DM[0-9]{2}$ ]] || { echo "UNTIL=$UNTIL: a step id like DM27"; exit 2; }
  eval "_$(declare -f step)"
  step() { _step "$@"; [ "$1" != "$UNTIL" ] || { echo "----"; if [ "$FAILS" -eq 0 ]; then echo "RESULT PASS (until $UNTIL, the machines kept)"; else echo "RESULT FAIL ($FAILS)"; fi; exit "$FAILS"; }; }
fi
step DM01 "mesh host init: lighthouse and control plane (and Cilium with CNI=cilium)" host_init
step DM02 "the Doom image (Odamex 12.3.0, FreeDM 0.13.0, pinned) is built once and cached by the hash of its inputs" image
step DM03 "romero, carmack and petersen ask; one tick admits all three" admitted
step DM04 "the three join and are Ready" joined
step DM05 "the image is loaded into the three nodes (no registry, nothing pulled)" loaded
step DM06 "romero: the server (a pod, a UDP Service on 10666) is up on FreeDM MAP15 and not announced to the public master servers" server_up
step DM07 "the robots: one in each namespace (romero's beside his server), and a UDP echo in each, all Ready" robots_up
step DM08 "no consent: carmack's and petersen's robots get no answer from romero's server, and his log has no player" no_consent
step DM09 "romero invites carmack: one consent is not a party; carmack still gets no answer and the log has no player" one_side
step DM10 "carmack accepts: the tick opens 10666/UDP between romero and carmack" open_party
step DM11 "the deathmatch starts: romero's robot, then carmack's through the party, both in the game" start_match
step DM12 "D7: a spectator follows carmack in a watcher pod pinned to carmack's node; server and client log name it" watcher_up
step DM13 "D7: same-node Pod-IP returns authenticated changing JPEG frames; no port-forward or hostPort" watcher_local_frames
step DM14 "with carmack playing, petersen still gets no answer and carmack and petersen do not reach each other (negative)" third_out
step DM15 "romero invites petersen and she accepts: a second pair opens; carmack and petersen stay closed, both ways" third_in
step DM16 "D7: petersen's node and pod cannot reach carmack's watcher Pod IP" watcher_isolation
step DM17 "petersen's robot joins through her own party, sees MAP15, runs and shoots, quits: three players" play_third
step DM18 "the long sessions end; carmack's screen is a GIF" finish_match
step DM19 "the server is the witness: the three players and announced spectator connected, joined/stayed/left" server_saw
step DM20 "the server saw exactly three match players, one each, and no extra match player" three_connects
step DM21 "carmack leaves: the tick closes the party, he gets no answer again, petersen's party stays open" leave_closes
step DM22 "two policies are left (romero and petersen's pair); reconcile twice says unchanged" idempotent
step DM23 "nothing non-free is in the image: FreeDM only, no doom.wad or doom2.wad, both licences present" free_only
step DM24 "D6: with no own node but the control plane, mesh host watch init refuses and makes nothing" watch_refused
step DM25 "D6: the host's own machine joins (trust own); watch init makes watch-host: restricted, its own quota, no credential but the host's" own_joins
step DM26 "D6: the host asks romero (watch invite): one consent opens nothing; a pod of watch-host, on hostpc, gets no answer" host_watch_one_side
step DM27 "D6: romero accepts watch-host; watch start runs the host's spectator on hostpc, not the control plane; the server names it; the host's views (the CLI and the console daemon) read its frames" host_watch_open
step DM28 "D6: the watcher guard refuses a watch-host pod that names the control plane, tolerates its taint or is shareable; a plain one gets the affinity" watcher_guard
step DM29 "WB05: the host's spectator counts against watch-host's quota and, at the cap, one more is refused; its real CPU is measured" watch_cap
step DM30 "D6: watch leave closes the host's party at once; watch stop removes the spectator and its secret; watch down removes watch-host; romero's second robot ended cleanly" host_watch_closes
step DM43 "#163: the host's own machine renewed in place (the same key, a later end, still Ready); a pool place refused; a player fetches a renewal with his own kubeconfig; another machine's certificate is refused by Nebula and the old one comes back" renew_in_place
step DM31 "#102: petersen plays romero's game from her browser's path: her own game client on her node, no hostPort; the server says she joined" play_up
step DM32 "#102: from her node her keys move her game (frames change with keys, hardly without); no secret, the console key, Enter and another node are refused; latency measured" play_keys
step DM33 "#102: the host stops romero's game server (game stop) and starts it again (game start) on his node; a second start changes nothing" host_game
step DM55 "#211: petersen's machine, which joined by invite, seats an AI agent: as her own account, edge-mesh agent start puts her player in romero's game; over edge-mesh agent mcp an order takes it to the place it names, what is not an order is refused, and each answer's time is measured; carmack's credential does not reach her seat; stop leaves no pod" agent_joins
step DM34 "LV08: the house match (#113): house is the host's (own node, no credential); its server, two robots and a spectator for each run on hostpc; its frames change, and when robot-a joins again its spectator follows it again (#120)" dumped house_up
step DM40 "#121: the robots' brains: robot-a plays reflex (it reads its own screen) and robot-b the old pattern, as asked; over 5 minutes each robot's CPU and throttling are measured and the frags counted (data, not a condition)" dumped brains
step DM44 "#129: the host changes robot-b's brain to reflex with mesh host bot-profile: only robot-b starts again, its pod runs reflex and reads its own screen, robot-a is not touched; mesh host bots says so" dumped bot_profile
step DM45 "#131: inside robot-a's pod, MAP15 read from the WAD as a graph: 8 deathmatch starts, all reachable from the first, the rocket launcher among the weapons, an A* path from a start to it" dumped map_graph
step DM47 "#130: inside robot-a's pod, its status bar read from its own screen with the WAD's own font (no model): health, ammo, armour, frags and the four ammo counters, in well under 200 ms; the brain keeps its latest reading fresh in /tmp/perception.json with the events" dumped perceive
step DM48 "#132: robot-b plays tactical (a state machine on its screen and its status bar, the weapon by a score, never a rocket at a wall) against robot-a on reflex for 5 minutes; it reads its status bar, and by the server's own obituaries it kills itself with its own rockets no more often than reflex (one unlucky splash allowed); both robots' counts are shown" dumped tactics
step DM35 "L3-L5: a page server and the streamer: the page shows the house's changing frames, one view per robot named robot-a and robot-b, and the broadcast notice; only the house's spectators are read, nothing is on the page's disk" dumped live_on
step DM36 "L8, LV09: the open house offers a party to every player and opens nothing; petersen accepts with a nickname (never without one or with her player name), plays in the house match from her node under it, the server never sees her player name, and the page counts her; #120: each player in the house gets a view by nickname (petersen and carmack: two players, two views), a nickname taken is refused, romero who never accepted is never shown; #148: carmack playing under petersen's nickname closes his house party and his view" dumped house_offer
step DM52 "#190: the host sets robot-b to easy with mesh host bot-profile robot-b tactical easy: only robot-b starts again, its brain runs with that difficulty, mesh host bots says so; a difficulty that is not one is refused" dumped difficulty
step DM53 "#134: robot-b looks at its screen with a small neural network, on its pod's CPU: it finds the players in pictures of matches it never learned from (precision and recall of 0.6 or more, under 100 ms each), then plays 5 minutes against foes in their own colours and aims at them; its CPU and throttling are shown" dumped detects
step DM56 "#138: robot-b plays strategist: a language model (a stand-in outside the cluster) says what to do next, asked through the house's gateway with the robot's own key, and its reflexes do it; the gateway and the key go, and the same pod plays on" dumped plans
step DM54 "#201: petersen greets robot-a from her tab (the key 8, a fixed line on the game's chat) and robot-a answers there, in words of a model the host chose (here a stand-in on the host, one request at a time); a line with a number nobody told it is not said; switched off, it is silent, and neither the model's address nor its key is in a log or a pod" dumped talks
step DM41 "#122, LV15-LV19: with the house open and on the air, a visitor drives robot-a from the page: a puzzle buys a session cookie (HttpOnly, Secure, SameSite=Strict), a second robot from the same address and a key not in the list are refused, the held keys reach robot-a only, letting go empties them" dumped drive
step DM46 "#172, #180: a visitor's key reaches the robot's pod in under 500 ms (median of six presses and releases, measured from the page to the pod's /tmp/drive): the page holds the host's pull until the keys change, one channel stays open to the robot; and what the driver sees keeps up: turning for 4 s gives at least 6 new frames (the host's checks never hold the frames)" dumped drive_lag
step DM49 "#186: robot-a's 10-minute session runs out while it is driven: the same brain plays on in the same game, also between two keys; a minute after the last key the session ends" dumped drive_session
step DM37 "LV06: house close withdraws the offers and closes her party (the players' views go with it, #120); panic takes the page offline and clearing it brings it back" dumped house_close
step DM51 "#177: inside robot-a's pod, where it is: its own game's readout, the sector of MAP15 it stands in, read again within seconds and moving with it over 30 s" dumped where_am_i
step DM50 "#133: a team match in the house: robot-a and robot-b on the team brain (blue) against two on tactical (red), friendly fire on, 5 minutes: they aim, call each other on the team chat, hear it, and few of those they kill are a teammate: at most a quarter, or two (the server's obituaries); then a deathmatch again" dumped team_match
step DM38 "#119: live auto puts the house match on the air with nobody starting it, starts again a missing robot and a dead streamer; #152: it syncs the players' views with no tick (a view nobody accepted goes); the console API's live-off keeps it off the air while the match runs, live-on (plan, confirm) brings it back; house down removes it all" dumped live_auto
step DM39 "#119: the panel reads the running cluster (nodes, the kubelets CPU and memory, WireGuard, the house) as counts and states only, no name or address; a profile off list only narrows it, an unknown field is refused" panel_real
step DM42 "#162: mesh host expiries lists the CAs, the lighthouse, the control plane and the host's own machine (its 2-hour certificate) soonest first, and the ticks of this run warned about that certificate once per end (DM43 renews it: a new end)" dumped expiries_seen

[ -z "$SC" ] || [ "$FAILS" -ne 0 ] || { cp "$OUTD/match.gif" "$SC/match.gif"; for s in player host; do   # only a run that passed becomes a recording (the GIF first: down removes the state)
  python3 "$SCP" redact "$SC/$s.raw" "$SC/$s.tsv" --strip "$STATE/" --strip "$POC/" --strip "${POC%/*}/" || FAILS=$((FAILS+1)); done; }
if [ "${KEEP:-0}" != 1 ]; then "$POC/vm/down.sh" >/dev/null 2>&1; fi
echo "----"
if [ "$FAILS" -eq 0 ]; then echo "RESULT PASS"; else echo "RESULT FAIL ($FAILS)"; fi
[ "$FAILS" -eq 0 ]
