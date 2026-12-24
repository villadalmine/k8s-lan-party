#!/usr/bin/env bash
# make poc-agones: the house's match as a Kubernetes resource (issue #207, docs/AGONES.md), end to end on Incus VMs. The host's own machine,
# hostpc, runs the match and Agones; carmack joins the game by invite and plays the house's match as eagle, through a party. It is off by
# default and asks for its permissions; chosen, the match is a Fleet of one: Ready with only the robots in it, Allocated while eagle plays. A
# new version waits for eagle to leave; a server that hangs (SIGSTOP: its pod still "Running") or dies is replaced. Taken back, nothing is
# left, and the plain pod plays as before. Needs a Linux host with Incus. PASS/FAIL per step; identical across runs. CNI=cilium by default;
# CNI=flannel also runs (another network rule). KEEP=1 leaves the VMs.
set -u
export RUNTIME=incus MAX_VMS=4 CNI="${CNI:-cilium}" TAINT=no
. "$(dirname "$0")/lib.sh"
. "$POC/vm/lib-vm.sh"
"$POC/vm/down.sh" >/dev/null 2>&1
mkdir -p "$STATE"
LOG="$CACHE/poc-agones.log"; : >"$LOG"
MESH="$POC/mesh"; OWN=hostpc; NICK=eagle
export POOL_CONFIG="$STATE/pool-test.yaml"
sed -e "s/^lease_seconds: [0-9]*/lease_seconds: 7200/" -e "s/^idle_kick_seconds: [0-9]*/idle_kick_seconds: 0/" "$POC/pool.yaml" >"$POOL_CONFIG"
unset ADMISSION_NOTIFY_CMD ADMISSION_NOTIFY_IP

ready() { [ "$(k get node "$1" -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}' 2>/dev/null)" = True ]; }
out_has() { local want="$1"; shift; local o; o=$("$@" 2>&1); echo "$o"; echo "$o" | grep -qF -- "$want"; }
C() { incus exec emesh-carmack -- edge-mesh "$@"; }
H() { k -n house "$@"; }
matches() { H get gameservers.agones.dev -o jsonpath='{range .items[*]}{.metadata.name} {.status.state} {.spec.template.spec.containers[0].image}{"\n"}{end}'; }
in_state() { matches | grep -q " $1 "; }                       # in_state <state>
other_ready() { matches | grep -v "^$1 " | grep -q ' Ready '; }  # another match than <name> is Ready
match() { matches | grep -E ' (Ready|Allocated) ' | head -1 | cut -d' ' -f1; }
answers() { H exec "$1" -c c -- python3 -c 'import socket, struct
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(3); s.sendto(struct.pack("<i", 777123), ("127.0.0.1", 10666)); s.recv(4096)'; }
sig() { H exec "$1" -c c -- sh -c 'for c in /proc/[0-9]*/comm; do [ "$(cat "$c" 2>/dev/null)" != odasrv ] || { p=${c#/proc/}; kill -'"$2"' "${p%/comm}" && echo "sent '"$2"'"; }; done' | grep -q sent; }
left_over() { k get customresourcedefinitions,clusterroles,clusterrolebindings,apiservices,mutatingwebhookconfigurations,validatingwebhookconfigurations,priorityclasses,namespaces -o name | grep -i agones
  k get serviceaccounts,rolebindings,poddisruptionbudgets,networkpolicies -n house -o name | grep -iE 'agones|match-to-api'; }
dumped() { "$@" || { echo "---- the house when the step failed"; matches; H get pods,services -o wide; H get events --sort-by=.lastTimestamp | tail -15; k get pods -n agones-system -o wide
  H logs "$(match)" -c hook --tail=15; tail -5 "$STATE/eagle.out"; return 1; }; }

image() { local out; out=$("$POC/doom/build.sh") || { echo "$out"; return 1; }; DOOM_IMG=$(echo "$out" | tail -2 | head -1); TAR=$(echo "$out" | tail -1); [ -s "$TAR" ] && [ -n "$DOOM_IMG" ]; }
load() { incus file push -q "$TAR" "emesh-$1/root/doom.tar" && incus exec "emesh-$1" -- sh -c 'k3s ctr -n k8s.io images import /root/doom.tar >/dev/null && rm -f /root/doom.tar'; }
game_up() { "$MESH" host init && image && { [ "$CNI" != cilium ] || "$POC/cilium.sh"; } || return 1
  "$POC/issue.sh" "$OWN" "${LH_NEB%.*}.60" own 24h && node_guard && vm_new "$OWN" && incus exec "emesh-$OWN" -- edge-mesh join /bundle --accept-golden-rule &&
  wait_for 420 ready "$OWN" && k label node "$OWN" node-restriction.kubernetes.io/trust=own --overwrite || return 1
  "$MESH" host request carmack --ip 198.51.100.20 && "$MESH" host auto on && "$MESH" host auto --once && vm_new carmack &&
  incus exec emesh-carmack -- edge-mesh join /bundle --accept-golden-rule && wait_for 420 ready carmack && load "$OWN" && load carmack && "$MESH" host house init; }
asks_first() { local o rc; out_has "house: pod" "$MESH" host house engine || return 1
  o=$("$MESH" host house engine agones 2>&1); rc=$?; echo "$o"; [ "$rc" -eq 2 ] && echo "$o" | grep -q "read every Secret of this cluster" && [ -z "$(left_over)" ]; }
installed() { out_has "under Agones from its next start" "$MESH" host house engine agones --accept-cluster-wide || return 1
  local p; p=$(k get pods -n agones-system -o jsonpath='{range .items[*]}{.metadata.labels.agones\.dev/role} {.spec.nodeName}{"\n"}{end}' | sort); echo "$p"
  [ "$p" = "$(printf 'controller %s\nextensions %s' "$OWN" "$OWN")" ] || return 1
  [ -z "$(k get services -A -o jsonpath='{range .items[*]}{.spec.type} {.metadata.name}{"\n"}{end}' | grep -E '^(LoadBalancer|NodePort)')" ]; }
match_up() { "$MESH" host house start && wait_for 120 in_state Ready || return 1
  local m; m=$(match); H get pod "$m" -o json | python3 -c '
import json, sys
p = json.load(sys.stdin)["spec"]; cs = p.get("initContainers", []) + p["containers"]
print(p["nodeName"], [c["name"] for c in cs]); sys.exit(0 if p["nodeName"] == sys.argv[1] and not any("hostPort" in x for c in cs for x in c.get("ports", [])) else 1)' "$OWN" || return 1
  local c; for c in c hook; do [ -z "$(H exec "$m" -c "$c" -- ls /var/run/secrets/kubernetes.io/serviceaccount)" ] || { echo "a token in the container $c"; return 1; }; done
  robots() { [ "$(H exec "$m" -c c -- grep -cE 'robot-[ab] joined the game' /tmp/server.log)" -ge 2 ]; }
  wait_for 180 robots && sleep 6 && in_state Ready && out_has "match $m Ready" "$MESH" host house status; }
eagle() { C kubectl exec doom-client -- env PATTERN=a CONNECT_WAIT=60 client.sh doom.house.svc.cluster.local 10666 "$1" "$NICK" >"$STATE/eagle.out" 2>&1 & }
plays() { "$MESH" host house open >/dev/null; C party accept house --nick "$NICK" >/dev/null || return 1
  local o; o=$("$MESH" host house sync); echo "$o"; echo "$o" | grep -q "carmack -> house: active" && ! echo "$o" | grep -q "did not answer" || return 1
  "$POC/doom/pod.sh" client "$DOOM_IMG" | incus exec emesh-carmack -- edge-mesh kubectl apply -f - && C kubectl wait --for=condition=Ready pod/doom-client --timeout=180s || return 1
  [ "$(C kubectl auth can-i create gameservers.agones.dev 2>/dev/null | head -1)" = no ] || { echo "a player may make matches"; return 1; }
  eagle 240; wait_for 90 in_state Allocated && out_has "somebody plays" "$MESH" host house status; }
# another version of the match: the same tools with one line more in server.sh, so its image has another name
next_version() { local n="$STATE/next"; rm -rf "$n"; mkdir -p "$n" && tar -C "$POC" --exclude=.cache --exclude=.state --exclude=page/whatsnew -cf - . | tar -C "$n" -xf - &&
  echo "# the next version" >>"$n/doom/server.sh" && NEXT=$("$n/doom/build.sh" --name) && [ "$NEXT" != "$DOOM_IMG" ]; }
start_next() { EMESH_STATE="$STATE" EMESH_CACHE="$CACHE" "$STATE/next/mesh" host house start; }
update_waits() { local m; m=$(match); in_state Allocated && next_version || return 1
  out_has "is not on $OWN" start_next && ! matches | grep -qF "$NEXT" || return 1                          # no image there: the match stays
  incus exec "emesh-$OWN" -- k3s ctr -n k8s.io images tag "$DOOM_IMG" "$NEXT" >/dev/null || return 1
  listed() { k get nodes -o json | python3 "$POC/agones.py" lacks --image "$NEXT" | grep -q . && return 1; return 0; }
  wait_for 120 listed && out_has "goes to $NEXT when nobody plays" start_next || return 1
  sleep 20; matches; matches | grep -q "^$m Allocated $DOOM_IMG\$" && ! H exec "$m" -c c -- grep -E "$NICK (disconnected|timed out)" /tmp/server.log || return 1
  updated() { matches | grep -q " Ready $NEXT\$"; }
  wait_for 300 updated && grep "left the game" "$STATE/eagle.out" || return 1                              # eagle played to the end
  EMESH_STATE="$STATE" EMESH_CACHE="$CACHE" "$STATE/next/mesh" host house start || return 1                # what live auto runs then: the robots and views follow
  [ "$(H get pods doom-bot-a doom-bot-b doom-watch-house doom-watch-house-b -o jsonpath='{.items[*].spec.containers[0].image}' | tr ' ' '\n' | sort -u)" = "$NEXT" ]; }
hung() { local m t; m=$(match); answers "$m" && sig "$m" STOP && t=$(date +%s) && ! answers "$m" || return 1
  [ "$(H get pod "$m" -o jsonpath='{.status.phase}')" = Running ] && wait_for 90 other_ready "$m" && echo "another match Ready $(($(date +%s) - t)) s after the server hung" && answers "$(match)"; }
killed() { local m; m=$(match); sig "$m" KILL && wait_for 60 other_ready "$m" && answers "$(match)" &&
  robots_back() { [ "$(H exec "$(match)" -c c -- grep -cE 'robot-[ab] joined the game' /tmp/server.log)" -ge 2 ]; } && wait_for 240 robots_back; }
machine_off() { # the host's machine without power: no match, and yet a player can be removed (an API of Agones's there would hold it); then all is back
  incus stop -f "emesh-$OWN" && sleep 5 && "$MESH" host kick carmack && [ -z "$(k get namespace play-carmack --ignore-not-found -o name)" ] || { incus start "emesh-$OWN"; return 1; }
  incus start "emesh-$OWN" && wait_for 240 incus exec "emesh-$OWN" -- true && incus exec "emesh-$OWN" -- edge-mesh start || return 1
  playable() { local m; m=$(match); [ -n "$m" ] && answers "$m"; }
  wait_for 420 playable; }
taken_back() { local rc; "$MESH" host house engine pod; rc=$?; [ "$rc" -eq 3 ] || { echo "exit $rc with a match running"; return 1; }
  "$MESH" host house stop && out_has "Agones is not installed" "$MESH" host house engine pod && [ -z "$(left_over | tee /dev/stderr)" ] || return 1
  "$MESH" host house start && H wait --for=condition=Ready pod/doom-server --timeout=60s && wait_for 60 answers doom-server && "$MESH" host house stop; }
house_down() { "$MESH" host house engine agones --accept-cluster-wide && "$MESH" host house start && wait_for 120 in_state Ready && "$MESH" host house down &&
  [ -z "$(left_over 2>/dev/null)" ] && [ -z "$(k get namespace house --ignore-not-found -o name)" ]; }

step AG01 "a game with the host's own machine, a player who joined by invite and the match's image on both" game_up
step AG02 "off by default: the match's engine is a plain pod; asked for Agones without accepting its permissions, mesh names them and installs nothing" asks_first
step AG03 "accepted: its controller and extensions run on the host's own machine only; no LoadBalancer and no NodePort in the game" installed
step AG04 "the match is a Fleet of one on the host's machine: no port on it, no token in the server's or the hook's container; with its two robots inside it is Ready" dumped match_up
step AG05 "a player joins it through a party: the match is Allocated and the host's status says somebody plays; a player may not make matches" dumped plays
step AG06 "a new version with the player inside: without its image the match stays; with it, the player plays to the end and then the new version is Ready" dumped update_waits
step AG07 "the server hangs while its pod says Running: another match is Ready and answers" dumped hung
step AG08 "the server is killed: another match is Ready, and the robots are back in it" dumped killed
step AG09 "the host's machine loses its power: a player is still removed from the game; back on, there is a match again" dumped machine_off
step AG10 "taken back: refused while a match runs; then nothing of Agones is left, and the match runs as a plain pod" taken_back
step AG11 "mesh host house down with Agones on removes the match, the house and Agones" house_down

[ "${KEEP:-0}" = 1 ] || { "$POC/vm/down.sh" >/dev/null 2>&1; }
if [ "$FAILS" -eq 0 ]; then echo "RESULT PASS"; else echo "RESULT FAIL ($FAILS) - log: $LOG"; fi
[ "$FAILS" -eq 0 ]
