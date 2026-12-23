#!/usr/bin/env bash
# rent-gpu.sh (#140): rent one GPU by the minute on Google Cloud, measure the model that talks on it (poc/talk-bench.sh), and give it back.
#   examples/gcp/rent-gpu.sh plan     what it would create, and the most it can cost; creates nothing
#   examples/gcp/rent-gpu.sh run --yes-spend     create, measure, delete, and prove nothing is left; the result goes to OUT
#   examples/gcp/rent-gpu.sh left     what of this example is in the project: "OK: nothing left", or the list and exit 1
#   examples/gcp/rent-gpu.sh down     delete whatever is left
# Settings: PROJECT (gcloud's), ZONE, GPU (T4), MACHINE, MINUTES (the hard limit: Google deletes the machine then, even with this computer off).
# Three things end it: this script when it has the result or fails, the machine itself when it is done, and Google at MINUTES.
# The machine is a spot one, takes no login (no key, no service account) and gets only this repository's public files; the result is read from its
# serial port. It does not join a game: `edge-mesh join` on a rented machine is the same as on any other (docs/JOIN.md).
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
PROJECT=${PROJECT:-$(gcloud config get-value project 2>/dev/null)} ZONE=${ZONE:-europe-west4-a} GPU=${GPU:-nvidia-tesla-t4} MACHINE=${MACHINE:-n1-standard-4}
MINUTES=${MINUTES:-40} HOURLY=${HOURLY:-0.50} NAME=k8slp-gpu LABEL=k8s-lan-party=gpu-bench OUT=${OUT:-$PWD/gpu-bench}
IMAGE=common-cu129-ubuntu-2404-nvidia-580-v20261215
LLAMA_URL=https://github.com/ggml-org/llama.cpp/releases/download/b13649/llama-b13649-bin-ubuntu-vulkan-x64.tar.gz
LLAMA_SHA=5a67cb2a91366ca88588556c617c9e20e8c60df2fcd021057c97c5df0f54e4c4
MODEL_URL=https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/e87f176479d0855a907a41277aca2f8ee7a09523/Qwen3.5-4B-Q8_0.gguf
MODEL_SHA=10cc391b403021dd11c614679d2fd92f611c3681d29e29651b717316965d61e1
[[ $MINUTES =~ ^[0-9]+$ ]] && ((MINUTES >= 10 && MINUTES <= 120)) || { echo "MINUTES: 10 to 120" >&2; exit 2; }
[ -n "$PROJECT" ] || { echo "no project: PROJECT=<your Google Cloud project>" >&2; exit 2; }
g() { gcloud --project "$PROJECT" --quiet "$@"; }
left() { # everything of this example, by its label; a call that fails is an error (2), never "nothing left"
  local vms disks
  vms=$(g compute instances list --filter="labels.$LABEL" --format="value(name,zone.basename(),status)") || return 2
  disks=$(g compute disks list --filter="labels.$LABEL OR name=$NAME" --format="value(name,zone.basename())") || return 2
  [ -n "$vms$disks" ] || { echo "OK: nothing left"; return 0; }
  echo "LEFT: machines: ${vms:-none}; disks: ${disks:-none}"; return 1; }
down() {
  local n z
  while read -r n z; do [ -z "$n" ] || g compute instances delete "$n" --zone "$z" --delete-disks=all; done \
    < <(g compute instances list --filter="labels.$LABEL" --format="value(name,zone.basename())")
  while read -r n z; do [ -z "$n" ] || g compute disks delete "$n" --zone "$z"; done \
    < <(g compute disks list --filter="labels.$LABEL OR name=$NAME" --format="value(name,zone.basename())")
  left; }
startup() { cat <<S
#!/bin/bash
exec >/dev/ttyS0 2>&1
trap 'echo "K8SLP end"; sleep 20; poweroff' EXIT
set -eu; mkdir -p /b && cd /b
meta() { curl -sf -H Metadata-Flavor:Google "http://metadata.google.internal/computeMetadata/v1/instance/attributes/\$1"; }
for f in talk.py talk.yaml brains.py brains.yaml talk-bench.sh; do meta "f-\${f//./-}" >"\$f"; done
curl -sSfL -o m.gguf "$MODEL_URL" & curl -sSfL -o l.tgz "$LLAMA_URL"; wait
echo "$MODEL_SHA  m.gguf" | sha256sum -c; echo "$LLAMA_SHA  l.tgz" | sha256sum -c
mkdir -p l && tar xzf l.tgz -C l --strip-components=1
for i in \$(seq 60); do nvidia-smi -L && break; sleep 5; done
export DEBIAN_FRONTEND=noninteractive; apt-get -qq update; apt-get -qq install -y libvulkan1 python3-yaml >/dev/null
echo "K8SLP gpu \$(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader)"
export LLAMA=/b/l/llama-server LD_LIBRARY_PATH=/b/l
OUT=/b/gpu bash talk-bench.sh m.gguf Vulkan0 | sed 's/^/K8SLP /'
grep "eval time" /b/gpu/server.log | tail -2 | sed 's/^/K8SLP /'
echo "K8SLP json \$(gzip -c /b/gpu/lines.json | base64 -w0)"
S
}
case "${1:-}" in
  plan)
    echo "one $MACHINE spot machine with one $GPU, $ZONE, project $PROJECT, a 50 GB disk; deleted at $MINUTES min at the latest"
    python3 -c "print(f'at most about {$MINUTES / 60 * $HOURLY:.2f} USD (HOURLY=$HOURLY USD, a high guess for the GPU, the machine, its disk and address; look up today\'s price)')" ;;
  run)
    [ "${2:-}" = --yes-spend ] || { echo "this rents a machine that costs money: see 'plan', then: $0 run --yes-spend" >&2; exit 2; }
    left || { echo "something is there already: $0 down" >&2; exit 1; }
    mkdir -p "$OUT"; t=$(mktemp -d); startup >"$t/startup"
    files=startup-script=$t/startup
    for f in talk.py talk.yaml brains.py brains.yaml talk-bench.sh; do files+=",f-${f//./-}=$ROOT/poc/$f"; done
    began=$(date +%s)
    trap 'rm -rf "$t"; echo "giving it back"; down; echo "rented for about $((($(date +%s) - began + 59) / 60)) min"' EXIT
    trap 'exit 130' INT TERM
    g compute instances create "$NAME" --zone "$ZONE" --machine-type "$MACHINE" --accelerator "type=$GPU,count=1" --provisioning-model=SPOT \
      --max-run-duration="${MINUTES}m" --instance-termination-action=DELETE --no-service-account --no-scopes --labels "$LABEL" \
      --image-project=deeplearning-platform-release --image="$IMAGE" --boot-disk-size=50GB --boot-disk-type=pd-balanced \
      --metadata=block-project-ssh-keys=true,install-nvidia-driver=True --metadata-from-file="$files" >/dev/null
    until grep -q "K8SLP end" "$OUT/serial.log" 2>/dev/null; do
      (($(date +%s) - began < MINUTES * 60)) || { echo "no result in $MINUTES min" >&2; exit 1; }
      sleep 15; g compute instances get-serial-port-output "$NAME" --zone "$ZONE" >"$OUT/serial.new" 2>/dev/null || {
        g compute instances describe "$NAME" --zone "$ZONE" --format="value(status)" >/dev/null 2>&1 || { echo "the machine is gone (a spot one can be taken back)" >&2; exit 1; }; continue; }
      mv "$OUT/serial.new" "$OUT/serial.log"
    done
    grep -o "K8SLP .*" "$OUT/serial.log" | grep -v "K8SLP json\|K8SLP end" | cut -c7- | tr -d '\r' || true
    grep -o "K8SLP json .*" "$OUT/serial.log" | tail -1 | tr -d '\r' | cut -d' ' -f3 | base64 -d | gunzip >"$OUT/lines.json" && [ -s "$OUT/lines.json" ] || { echo "no result: read $OUT/serial.log" >&2; exit 1; }
    echo "the lines: $OUT/lines.json" ;;
  left) left ;;
  down) down ;;
  *) sed -n '2,11s/^# \{0,1\}//p' "$0"; exit 2 ;;
esac
