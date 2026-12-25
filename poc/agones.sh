#!/usr/bin/env bash
# Agones, trimmed for one small host (#207, docs/AGONES.md): agones.sh install|remove, run by `mesh host house engine`.
# Only its controller and its extensions (the webhooks), one replica each, on the host's own machine: the controller may read every Secret and
# create pods in every namespace. Not installed: the ping and allocator services (each a LoadBalancer: a port open on the machine).
#   persistentLogs=false        true reserves 10 GB of disk per replica
#   cloudProduct=generic        "auto" looks for a cloud's own webhook
#   crds.cleanupOnDelete=false  its cleanup job names no machine: it could run on a player's, with an account that deletes matches. The host
#                               stops the match first (mesh refuses otherwise), so there is nothing for it to clean
#   the extensions' disruption budget is deleted: with one replica it only blocks draining the machine
#   registerApiService=false    its allocation API is one more API group served from that one machine, and while a group does not answer
#                               Kubernetes finishes no namespace's deletion: with the machine off, no player could be removed
set -eu
. "$(dirname "$0")/lib.sh"
NS=agones-system
admits() { python3 "$POC/agones.py" fleet --image none | k apply --dry-run=server -f -; }   # its webhook answers: it checks a Fleet and makes none
case "${1:-}" in
  install)
    f=()
    for p in controller extensions; do
      f+=(--set "agones.$p.replicas=1" --set "agones.$p.persistentLogs=false" --set "agones.$p.numWorkers=4"
        --set "agones.$p.nodeSelector.node-restriction\.kubernetes\.io/trust=own"
        --set "agones.$p.resources.requests.cpu=20m" --set "agones.$p.resources.requests.memory=64Mi" --set "agones.$p.resources.limits.memory=256Mi")
    done
    helm_cp upgrade --install agones agones --repo https://agones.dev/chart/stable --version "$AGONES_VERSION" -n "$NS" --create-namespace \
      "${f[@]}" --set agones.ping.install=false --set agones.allocator.install=false --set agones.cloudProduct=generic --set agones.registerApiService=false \
      --set agones.crds.cleanupOnDelete=false --set agones.metrics.prometheusEnabled=false --set agones.metrics.prometheusServiceDiscovery=false \
      --set agones.image.sdk.cpuLimit=100m --set agones.image.sdk.memoryRequest=32Mi --set agones.image.sdk.memoryLimit=64Mi \
      --set 'gameservers.namespaces={house}' --wait --timeout "${HELM_TIMEOUT:-10m}"
    k delete poddisruptionbudget agones-extensions-pdb -n "$NS" --ignore-not-found
    wait_for 60 admits || { echo "agones: its webhook does not answer" >&2; exit 1; } ;;   # a moment after its pods are Ready
  remove)
    helm_cp uninstall agones -n "$NS" --ignore-not-found --wait --timeout "${HELM_TIMEOUT:-5m}"
    k delete namespace "$NS" --ignore-not-found --wait=true --timeout=120s ;;
  *) echo "usage: agones.sh install|remove" >&2; exit 2 ;;
esac
