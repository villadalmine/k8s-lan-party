#!/usr/bin/env python3
"""What each joined machine has (#139): CPU and memory as its kubelet says, and the GPU its owner's `edge-mesh join` (or `edge-mesh
hardware`) found and declared as labels on its own node. A declaration is the player's word: it decides which brain is worth trying on
that machine, never what anybody may do.

  k get nodes -o json | hardware.py [--json]     mesh host hardware
"""
from __future__ import annotations

import argparse
import json
import re
import sys

GPU, GPU_MIB, GPU_COUNT = "edge-mesh.io/gpu", "edge-mesh.io/gpu-mib", "edge-mesh.io/gpu-count"
MODEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,61}[A-Za-z0-9])?")
UNIT = {"": 1, "Ki": 1024, "Mi": 1024 ** 2, "Gi": 1024 ** 3, "Ti": 1024 ** 4}


def number(text, most: int) -> int:
    """A label is written by somebody else's machine: anything but a sensible number is 0."""
    return int(text) if re.fullmatch(r"[0-9]{1,9}", str(text)) and int(text) <= most else 0


def cpu(q) -> int:
    m = re.fullmatch(r"([0-9]+)(m?)", str(q))
    return 0 if not m else int(m[1]) * (1 if m[2] else 1000)


def mib(q) -> int:
    m = re.fullmatch(r"([0-9]+)(Ki|Mi|Gi|Ti)?", str(q))
    return 0 if not m else int(m[1]) * UNIT[m[2] or ""] // 1024 ** 2


def machine(node: dict) -> dict:
    meta, status = node.get("metadata") or {}, node.get("status") or {}
    labels, has = meta.get("labels") or {}, status.get("allocatable") or {}
    model = labels.get(GPU, "")
    gpu = model if MODEL.fullmatch(model) else ""
    return {"name": meta.get("name", ""), "cpu_millicores": cpu(has.get("cpu", "")), "memory_mib": mib(has.get("memory", "")),
            "gpu": gpu, "gpu_mib": number(labels.get(GPU_MIB, ""), 1 << 21) if gpu else 0,
            "gpus": (number(labels.get(GPU_COUNT, ""), 64) or 1) if gpu else 0,
            # what a pod can ask for: only when the NVIDIA device plugin runs there; a declared GPU without it is a GPU no pod can use yet
            "gpu_for_pods": number(has.get("nvidia.com/gpu", "0"), 64)}


def machines(nodes: dict) -> list[dict]:
    return sorted((machine(n) for n in nodes.get("items", [])), key=lambda m: m["name"])


def table(rows: list[dict]) -> str:
    out = [f"{'NODE':<20} {'CPU':>6} {'MEMORY':>9}  GPU"]
    for m in rows:
        gpu = "-"
        if m["gpu"]:
            gpu = f"{str(m['gpus']) + ' x ' if m['gpus'] > 1 else ''}{m['gpu']}, " + (f"{m['gpu_mib']} MiB" if m["gpu_mib"] else "its memory not said") + ("" if m["gpu_for_pods"] else " (no pod can use it: no device plugin there)")
        out.append(f"{m['name']:<20} {m['cpu_millicores'] / 1000:>6.1f} {m['memory_mib']:>5} MiB  {gpu}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        rows = machines(json.load(sys.stdin))
    except (ValueError, AttributeError) as e:
        print(f"hardware: the cluster's answer was not a list of nodes ({type(e).__name__})", file=sys.stderr)
        return 2
    print(json.dumps(rows) if a.json else table(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
