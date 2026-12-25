#!/usr/bin/env python3
"""The house's match as an Agones Fleet (#207, docs/AGONES.md): what `mesh host house` writes when its engine is agones.

    agones.py fleet --image I [--mode dm|team]   the Fleet of one match (JSON, for kubectl apply)
    agones.py net --cni cilium|flannel --api IP  the network rule its pod needs: the API server, and nothing else
    agones.py state                              stdin: kubectl get gameservers -o json; one line a match for the host
    agones.py runs                               stdin: the same; the image of the match that runs now
    agones.py lacks --image I                    stdin: kubectl get nodes -o json; the nodes the house may use without that image

No port on the machine (portPolicy None): players come through the Service and their party, as with the plain pod. The server's own
container is pod.sh's (test_agones.py compares them)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
TOKEN_PATH = "/var/run/secrets/kubernetes.io/serviceaccount"
LOCKED = {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}}
# our container and Agones's own beside the server: what a match needs over the plain pod (watcher.py adds it to the house's quota)
HOOK_LIMITS = {"cpu": "50m", "memory": "64Mi", "ephemeral-storage": "32Mi"}


def fleet(image: str, mode: str = "dm") -> dict:
    server = ["server.sh"] if mode == "dm" else ["/bin/sh", "-c", "GAME=team exec server.sh"]
    pod = {
        # Agones hides its account's token from the game's container only; the hook gets an empty directory over it (it needs no token)
        "metadata": {"labels": {"app": "doom-server"}, "annotations": {"kubectl.kubernetes.io/default-container": "c"}},
        "spec": {
            "terminationGracePeriodSeconds": 5,
            "securityContext": {"runAsNonRoot": True, "runAsUser": 65534, "seccompProfile": {"type": "RuntimeDefault"}},
            "volumes": [{"name": "tmp", "emptyDir": {"sizeLimit": "448Mi"}}, {"name": "no-token", "emptyDir": {"sizeLimit": "1Mi"}}],
            "containers": [
                {"name": "c", "image": image, "imagePullPolicy": "Never", "command": server, "securityContext": LOCKED,
                 "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}],
                 "resources": {"requests": {"cpu": "200m", "memory": "128Mi"}, "limits": {"cpu": "300m", "memory": "256Mi", "ephemeral-storage": "512Mi"}}},
                {"name": "hook", "image": image, "imagePullPolicy": "Never", "securityContext": LOCKED,
                 "command": ["python3", "-c", (HERE / "doom" / "match_hook.py").read_text()],
                 "volumeMounts": [{"name": "tmp", "mountPath": "/tmp", "readOnly": True}, {"name": "no-token", "mountPath": TOKEN_PATH, "readOnly": True}],
                 "resources": {"requests": {"cpu": "10m", "memory": "32Mi"}, "limits": HOOK_LIMITS}}]}}
    return {
        "apiVersion": "agones.dev/v1", "kind": "Fleet",
        "metadata": {"name": "doom", "namespace": "house", "annotations": {"edge-mesh/image": image, "edge-mesh/mode": mode}},
        "spec": {
            "replicas": 1, "strategy": {"type": "Recreate"},   # one match at a time: with two, the Service would send
            # each player to either. A match somebody plays is Allocated, and is waited for all the same
            "template": {"spec": {
                "container": "c", "health": {"initialDelaySeconds": 30, "periodSeconds": 5, "failureThreshold": 3},
                "ports": [{"name": "game", "portPolicy": "None", "container": "c", "containerPort": 10666, "protocol": "UDP"}],
                "template": pod}}}}


def net(cni: str, api: str) -> dict:
    """Agones's container in the match's pod reads and writes its GameServer through the API server; the house's NetworkPolicy closes that
    way. A pod's containers share the network: the game's reaches the API too, with no credential (docs/AGONES.md)."""
    md = {"name": "match-to-api", "namespace": "house"}
    match = {"matchLabels": {"agones.dev/role": "gameserver"}}
    if cni == "cilium":   # an ipBlock never matches a node of the cluster in Cilium: its own word for the API server
        return {"apiVersion": "cilium.io/v2", "kind": "CiliumNetworkPolicy", "metadata": md, "spec": {
            "endpointSelector": match, "egress": [{"toEntities": ["kube-apiserver"], "toPorts": [{"ports": [{"port": "6443", "protocol": "TCP"}]}]}]}}
    return {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy", "metadata": md, "spec": {
        "podSelector": match, "policyTypes": ["Egress"],
        "egress": [{"to": [{"ipBlock": {"cidr": f"{api}/32"}}], "ports": [{"port": 6443, "protocol": "TCP"}]}]}}


STATES = {"Allocated": "somebody plays: a new version waits until they leave", "Ready": "nobody plays but the robots",
          "Unhealthy": "its server stopped answering: Agones makes another", "Shutdown": "going away"}


def state(data: dict) -> list[str]:
    out = []
    for g in data.get("items", []):
        s = (g.get("status") or {}).get("state", "")
        out.append(f"{g['metadata']['name']} {s or 'Creating'}: {STATES.get(s, 'starting')}")
    return sorted(out)


def runs(data: dict) -> str:
    """The image of the match that is there to play in; "" while there is none, or while an older one still has somebody in it."""
    live = [g for g in data.get("items", []) if (g.get("status") or {}).get("state") in ("Ready", "Reserved", "Allocated")]
    images = {g["spec"]["template"]["spec"]["containers"][0]["image"] for g in live}
    return images.pop() if len(images) == 1 else ""


def lacks(data: dict, image: str) -> list[str]:
    from watcher import nodes
    has = {n["metadata"]["name"] for n in data.get("items", [])
           if any(image in (i.get("names") or []) for i in (n.get("status") or {}).get("images") or [])}
    return [n for n in nodes(data) if n not in has]


def main() -> int:
    ap = argparse.ArgumentParser(description="the house's match as an Agones Fleet")
    ap.add_argument("what", choices=["fleet", "net", "state", "runs", "lacks"])
    ap.add_argument("--image")
    ap.add_argument("--mode", choices=["dm", "team"], default="dm")
    ap.add_argument("--cni", choices=["cilium", "flannel"], default="flannel")
    ap.add_argument("--api")
    a = ap.parse_args()
    if a.what in ("fleet", "lacks") and not a.image or a.what == "net" and not a.api:
        ap.error("fleet and lacks need --image; net needs --api")
    if a.what == "fleet":
        print(json.dumps(fleet(a.image, a.mode)))
    elif a.what == "net":
        print(json.dumps(net(a.cni, a.api)))
    else:
        data = json.load(sys.stdin)
        lines = state(data) if a.what == "state" else [runs(data)] if a.what == "runs" else lacks(data, a.image)
        print("\n".join(lines), end="\n" if lines else "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
