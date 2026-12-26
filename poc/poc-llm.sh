#!/usr/bin/env bash
# make poc-llm: the house's language models behind one gateway (issues #42 and #137, docs/AI-GATEWAY.md), end to end on Incus VMs. hostpc is the
# host's own machine; carmack joins by invite. The model is a fake one (poc/llm_fake.py) in the lighthouse's VM, outside the cluster: it bills 100
# tokens in and 20 out for every question and writes down the credential it got. Proved: the gateway runs only on the host's machine, a client gets
# in with its own key only, a budget stops that client and nobody else, the count outlives the pod, and the provider's key is nowhere but there.
# Needs a Linux host with Incus. PASS/FAIL per step. CNI=cilium by default; CNI=flannel also runs. KEEP=1 leaves the VMs.
set -u
export RUNTIME=incus MAX_VMS=4 CNI="${CNI:-cilium}" TAINT=no
. "$(dirname "$0")/lib.sh"
. "$POC/vm/lib-vm.sh"
"$POC/vm/down.sh" >/dev/null 2>&1
mkdir -p "$STATE"
LOG="$CACHE/poc-llm.log"; : >"$LOG"
MESH="$POC/mesh"; OWN=hostpc; MODEL_AT="$LH_DOCKER_IP"; NS=ai-gateway
export POOL_CONFIG="$STATE/pool-test.yaml" LLM_CONFIG="$STATE/llm-test.yaml"
sed -e "s/^lease_seconds: [0-9]*/lease_seconds: 7200/" -e "s/^idle_kick_seconds: [0-9]*/idle_kick_seconds: 0/" "$POC/pool.yaml" >"$POOL_CONFIG"
sed -e "s/^  hour_tokens: [0-9]*/  hour_tokens: 100000/" -e "s/^  asks_a_minute: [0-9]*/  asks_a_minute: 20/" "$POC/llm.yaml" >"$LLM_CONFIG"
unset ADMISSION_NOTIFY_CMD ADMISSION_NOTIFY_IP
REAL="sk-real-$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n')"; (umask 077; printf '%s\n' "$REAL" >"$STATE/real.key")

ready() { [ "$(k get node "$1" -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}' 2>/dev/null)" = True ]; }
llm() { "$MESH" host llm "$@"; }
out_has() { local want="$1"; shift; local o; o=$("$@" 2>&1); echo "$o"; echo "$o" | grep -qF -- "$want"; }
refused() { local want="$1"; shift; local o rc; o=$("$@" 2>&1); rc=$?; echo "$o"; [ "$rc" -ne 0 ] && echo "$o" | grep -qF -- "$want"; }
asked() { incus exec emesh-lh -- cat /root/fake.log 2>/dev/null; }          # what reached the model's server
dumped() { "$@" || { echo "---- the gateway when the step failed"; k get pods,pvc,netpol -n "$NS" -o wide; k get events -n "$NS" --sort-by=.lastTimestamp | tail -15
  k logs -n "$NS" deploy/gateway -c gateway --tail=20; llm status; asked | tail -5 | sed "s/$REAL/<the real key>/"; return 1; }; }
client() { # client <namespace> <pod> <secret> [label]: a small pod with that client's key in its environment
  local label=""; [ -z "${4:-}" ] || label=', edge-mesh/llm: "yes"'
  k apply -f - <<YAML
apiVersion: v1
kind: Pod
metadata: {name: $2, namespace: $1, labels: {app: $2$label}}
spec:
  automountServiceAccountToken: false
  securityContext: {runAsNonRoot: true, runAsUser: 65534, seccompProfile: {type: RuntimeDefault}}
  containers:
  - name: c
    image: $LLM_METER_IMAGE
    command: [sleep, infinity]
    env: [{name: KEY, valueFrom: {secretKeyRef: {name: $3, key: key}}}, {name: URL, valueFrom: {secretKeyRef: {name: $3, key: url}}}]
    resources: {requests: {cpu: 5m, memory: 8Mi}, limits: {cpu: 50m, memory: 16Mi, ephemeral-storage: 16Mi}}
    securityContext: {allowPrivilegeEscalation: false, capabilities: {drop: [ALL]}}
YAML
  k wait --for=condition=Ready "pod/$2" -n "$1" --timeout=180s; }
ask() { # ask <namespace> <pod> <name> [key] [path]: one question; the answer, or what wget says of the refusal
  k exec -n "$1" "$2" -- sh -c 'wget -q -T 8 -O - --header "Authorization: Bearer ${2:-$KEY}" --header "Content-Type: application/json" --post-data "{\"model\": \"$1\", \"max_tokens\": 9999, \"max_completion_tokens\": 9999, \"n\": 3, \"messages\": [{\"role\": \"user\", \"content\": \"hi\"}]}" "$URL/${3:-chat/completions}" 2>&1; true' sh "$3" "${4:-}" "${5:-}"; }
answers() { local o; o=$(ask "$@"); echo "$o"; echo "$o" | grep -q "hello from the model"; }
says() { local want="$1"; shift; local o; o=$(ask "$@"); echo "$o"; echo "$o" | grep -q "$want"; }

game_up() { "$MESH" host init && { [ "$CNI" != cilium ] || "$POC/cilium.sh"; } || return 1
  "$POC/issue.sh" "$OWN" "${LH_NEB%.*}.60" own 24h && node_guard && vm_new "$OWN" && incus exec "emesh-$OWN" -- edge-mesh join /bundle --accept-golden-rule &&
  wait_for 420 ready "$OWN" && k label node "$OWN" node-restriction.kubernetes.io/trust=own --overwrite || return 1
  "$MESH" host request carmack --ip 198.51.100.20 && "$MESH" host auto on && "$MESH" host auto --once && vm_new carmack &&
  incus exec emesh-carmack -- edge-mesh join /bundle --accept-golden-rule && wait_for 420 ready carmack && "$MESH" host house init || return 1
  incus file push -q "$POC/llm_fake.py" emesh-lh/root/llm_fake.py && incus exec emesh-lh -- sh -c "nohup python3 /root/llm_fake.py $MODEL_AT 18080 /root/fake.log >/root/fake.out 2>&1 &"
  model_up() { incus exec emesh-lh -- python3 -c "import socket; socket.create_connection(('$MODEL_AT', 18080), 2)"; }
  wait_for 30 model_up; }
off_first() { out_has "llm: off" llm status && [ -z "$(k get namespace "$NS" --ignore-not-found -o name)" ] || return 1
  llm provider lab --url "http://$MODEL_AT:18080/v1" --key-file "$STATE/real.key" || return 1
  refused "say what it costs" llm model plan lab small && refused "no name has a model" llm on && [ -z "$(k get namespace "$NS" --ignore-not-found -o name)" ]; }
gateway_up() { llm model plan lab small --price 10,20 || return 1                  # a question costs 0.0014 USD
  [ -z "$(k get namespace "$NS" --ignore-not-found -o name)" ] || { echo "it started before mesh host llm on"; return 1; }
  llm on || return 1
  local n; n=$(k get pods -n "$NS" -o jsonpath='{.items[*].spec.nodeName}'); echo "runs on: $n"; [ "$n" = "$OWN" ] || return 1
  [ -z "$(k get services -A -o jsonpath='{range .items[*]}{.spec.type} {.metadata.name}{"\n"}{end}' | grep -E '^(LoadBalancer|NodePort)')" ] || return 1
  [ -z "$(k get clusterrolebindings,rolebindings -A -o json | grep -F "\"$NS\"")" ] || { echo "it has a permission in the cluster"; return 1; }
  # and nowhere else, even when asked by name: the guard refuses a pod that names a player's machine
  k run stray -n "$NS" --image="$LLM_METER_IMAGE" --dry-run=client -o json | python3 -c '
import json, sys
p = json.load(sys.stdin); s = p["spec"]; s["nodeName"] = "carmack"
s["securityContext"] = {"runAsNonRoot": True, "runAsUser": 65534, "seccompProfile": {"type": "RuntimeDefault"}}
s["containers"][0]["securityContext"] = {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}}; print(json.dumps(p))' | refused "ValidatingAdmissionPolicy" k apply -f -; }
keys_work() { llm key robot-a && llm key carmack --day-usd 0.004 && client house asker llm-robot-a yes && client play-carmack asker llm-carmack yes || return 1
  [ "$(k get pod asker -n play-carmack -o jsonpath='{.spec.nodeName}')" = carmack ] && answers house asker plan && answers play-carmack asker plan || return 1
  asked | tail -1 | python3 -c '
import json, sys
d = json.loads(sys.stdin.read()); print({k: v for k, v in d.items() if k != "auth"}); sys.exit(0 if d["auth"] == "Bearer " + sys.argv[1] and d["max_tokens"] == 120 and not {"n", "max_completion_tokens"} & set(d) and d["model"] == "small" else 1)' "$REAL"; }
outsiders() { local before; before=$(asked | wc -l)
  says "401" house asker plan vk-not-a-key && says "403\|404" house asker talk && says "403" house asker plan "" completions || return 1   # another key; a name nobody answers; a way in without our limits
  client play-carmack loner llm-carmack && says "timed out" play-carmack loner plan || return 1             # the right key, without the label
  [ "$(asked | wc -l)" = "$before" ] || { echo "a refused question reached the model"; return 1; }
  [ "$(incus exec emesh-carmack -- edge-mesh kubectl auth can-i get secrets -n "$NS" 2>/dev/null | head -1)" = no ]; }
one_stops() { # 0.004 USD a day is less than three questions: carmack is stopped, robot-a is not, and the model hears no more of carmack
  local i; for i in 1 2 3; do ask play-carmack asker plan >/dev/null; done
  says "429" play-carmack asker plan && answers house asker plan && out_has "STOPPED" llm status || return 1
  local before; before=$(asked | wc -l); ask play-carmack asker plan >/dev/null; [ "$(asked | wc -l)" = "$before" ]; }
count_stays() { sleep 6; k delete pod -n "$NS" -l app=ai-gateway --wait=true --timeout=60s && k rollout status -n "$NS" deploy/gateway --timeout=120s || return 1
  says "429" play-carmack asker plan && answers house asker plan; }
real_key_hidden() { k get secrets -A -o json | python3 -c '
import base64, json, sys
real, bad, seen = sys.argv[1], [], 0
for s in json.load(sys.stdin)["items"]:
    where = s["metadata"]["namespace"] + "/" + s["metadata"]["name"]
    if real in s["metadata"].get("annotations", {}).get("kubectl.kubernetes.io/last-applied-configuration", "") or any(real in base64.b64decode(v).decode(errors="replace") for v in (s.get("data") or {}).values()):
        seen += where == "ai-gateway/config"; bad += [where] * (where != "ai-gateway/config")
print("in the gateway:", seen, "elsewhere:", bad); sys.exit(0 if seen == 1 and not bad else 1)' "$REAL" || return 1
  local o; o=$(k logs -n "$NS" deploy/gateway -c gateway --tail=-1; llm status --json; cat "$STATE/llm/llm.json"; k get pods -A -o yaml; k get configmaps -A -o yaml); ! echo "$o" | grep -qF "$REAL"; }
switches() { llm off lab && says "403\|404" house asker plan && llm on lab && answers house asker plan || return 1
  llm off && [ "$(k get deploy gateway -n "$NS" -o jsonpath='{.spec.replicas}')" = 0 ] && ! answers house asker plan && llm on && answers house asker plan || return 1
  llm key host --day-usd 0.10 && out_has "100 tokens in and 20 out" llm try plan; }
player_leaves() { "$MESH" host kick carmack && ! grep -q carmack "$STATE/llm/llm.json" && ! llm status | grep -q carmack && answers house asker plan; }
nothing_left() { "$MESH" host house down && ! llm status | grep -q "key robot-a" || { echo "the robot's key outlived the house"; return 1; }
  llm down && [ -z "$(k get namespace "$NS" --ignore-not-found -o name)" ] && [ -z "$(k get secrets,networkpolicies -n house -o name | grep llm)" ] || return 1
  sleep 5; k get pv; [ -z "$(k get pv -o name)" ] && out_has "llm: off" llm status; }

step LG01 "a game with the host's own machine, a player who joined by invite, the house's namespace, and a model's server outside the cluster" game_up
step LG02 "off by default: nothing of it in the cluster; a model whose price is not said is refused" off_first
step LG03 "on: the gateway runs on the host's machine only, with no port on it and no permission in the cluster; a pod there that names a player's machine is refused" dumped gateway_up
step LG04 "a robot's pod and a player's pod, on their own machines, get an answer with their own keys; the model's server saw the provider's key, and the answer's length was cut to ours" dumped keys_work
step LG05 "another key, a name nobody answers, and a pod without the label get nothing, and none of it reaches the model" dumped outsiders
step LG06 "the player's budget ends: the player is stopped, the robot is not, and status says so" dumped one_stops
step LG07 "the gateway's pod is deleted: the new one remembers what was spent" dumped count_stays
step LG08 "the provider's key is in the gateway's Secret and nowhere else: no other Secret, log, pod, status or state file" real_key_hidden
step LG09 "one provider off and on, the gateway off and on, and the host's own question through it" dumped switches
step LG10 "the player is kicked: their key is gone with them, and the robot's still works" dumped player_leaves
step LG11 "the house is taken down: the robot's key goes with it; llm down: no namespace, no key, no network rule and no volume left" nothing_left

[ "${KEEP:-0}" = 1 ] || { "$POC/vm/down.sh" >/dev/null 2>&1; }
if [ "$FAILS" -eq 0 ]; then echo "RESULT PASS"; else echo "RESULT FAIL ($FAILS) - log: $LOG"; fi
[ "$FAILS" -eq 0 ]
