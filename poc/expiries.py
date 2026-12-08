#!/usr/bin/env python3
"""What expires, and when (#162, part of #161): the mesh's two CAs, every node's mesh certificate (the lighthouse and the control
plane included) and every lease, soonest first.

On 2026-12-05 the week demo's 7-day certificates expired with no warning: every node but the control plane went NotReady and /live
went off the air. This module is what the host reads to see it coming:

    expiries.py list --state <EMESH_STATE> --nebula-cert <path> [--leases-file F] [--json]   (mesh host expiries)
    expiries.py warn --state ... --within <seconds>   the certificates that entered the window since the last call, once each

A certificate is public: this reads only the `.crt` files the host already keeps (never a key). Leases come from the admission
ledger (`admission.py leases --json`), passed as a file: this module changes nothing.
Standard library only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
import time
from pathlib import Path

WARN_SECONDS = 24 * 3600   # a certificate is warned about a day ahead (a lease: admission's lease_warning_seconds)
GONE_SECONDS = 24 * 3600   # a node certificate past its end by more than this is a node that left: no longer listed


def parse_time(s: str) -> int:
    """An RFC 3339 time from nebula-cert (`2026-12-05T12:27:01Z`, or with an offset or fractions) in epoch seconds."""
    return int(dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())


def iso(t: int) -> str:
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def left(seconds: int) -> str:
    if seconds <= 0:
        return "expired"
    d, r = divmod(seconds, 86400)
    h, r = divmod(r, 3600)
    return f"{d}d{h:02d}h" if d else f"{h}h{r // 60:02d}m"


def cert_ends(nebula_cert: str, path: Path) -> list[int]:
    """The notAfter of each certificate in a .crt file (a CA bundle may hold several), in epoch seconds. Unreadable: []."""
    return [end for end, _, _ in cert_info(nebula_cert, path)]


def cert_info(nebula_cert: str, path: Path) -> list[tuple[int, str, list]]:
    """(notAfter in epoch seconds, fingerprint, groups) of each certificate in a .crt file. Unreadable: []."""
    try:
        r = subprocess.run([nebula_cert, "print", "-json", "-path", str(path)], capture_output=True, text=True, timeout=20)
        if r.returncode != 0:
            return []
        try:                                   # one JSON document (a list, pretty-printed by recent versions)
            docs = [json.loads(r.stdout)]
        except ValueError:                     # or one document per line
            docs = [json.loads(x) for x in r.stdout.splitlines() if x.strip()]
        out = []
        for data in docs:
            for c in data if isinstance(data, list) else [data]:
                after = (c.get("details") or {}).get("notAfter") if isinstance(c, dict) else None
                if after:
                    out.append((parse_time(after), str(c.get("fingerprint", "")), list((c.get("details") or {}).get("groups") or [])))
        return out
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []


def collect(state: Path, nebula_cert: str, leases: list[dict], now: int) -> list[dict]:
    """Every expiring thing, soonest first: {kind, name, end, ends, left_seconds}; a node row also says `leased` (its certificate is
    its lease's: the lease is warned about). kind: ca, node, lease. A node is left out when its certificate is on the blocklist
    (revoked, expelled) or, for a player's node, ended more than GONE_SECONDS ago (it left: bundles are kept, a name stays taken). The
    lighthouse, the control plane and the host's own machines are always shown, expired or not: those never leave."""
    rows = []
    try:
        blocked = set((state / "blocklist").read_text().split())
    except OSError:
        blocked = set()
    leased = {str(l.get("name", "")) for l in leases if isinstance(l, dict)}
    for kind, name, path in (("ca", "persistent", state / "ca" / "ca.crt"), ("ca", "pool", state / "ca-pool" / "ca.crt")):
        if path.is_file():
            for end in cert_ends(nebula_cert, path)[:1]:
                rows.append({"kind": kind, "name": name, "end": end})
    bundles = state / "bundles"
    if bundles.is_dir():
        for b in sorted(p for p in bundles.iterdir() if p.is_dir()):
            info = cert_info(nebula_cert, b / "host.crt") if (b / "host.crt").is_file() else []
            if not info:
                continue
            end, fp, groups = info[0]
            core = b.name in ("lh", "cp") or bool({"own", "control-plane", "lighthouse"} & set(groups))
            if (fp and fp in blocked) or (end < now - GONE_SECONDS and not core):   # the host's own machines never "left": shown expired
                continue
            rows.append({"kind": "node", "name": b.name, "end": end, "leased": b.name in leased})
    for l in leases:
        if isinstance(l, dict) and isinstance(l.get("end"), int):
            rows.append({"kind": "lease", "name": str(l.get("name", "")), "end": l["end"]})
    for r in rows:
        r["ends"], r["left_seconds"] = iso(r["end"]), r["end"] - now
    return sorted(rows, key=lambda r: (r["end"], r["kind"], r["name"]))


def warn(rows: list[dict], said: dict, within: int, present: set[str] | None = None) -> list[dict]:
    """The certificates inside the window that were not said yet for this end; records them in `said` (the caller keeps it: the tick
    in its ledger, committed with the events). Not warned: leases and a node whose certificate is its lease's (admission warns the
    lease). A renewed certificate has a new end, so it is said again near its new end. A key is forgotten only when its node is no
    longer in `present` (its bundle is gone), never because a read failed this time."""
    new = []
    for r in rows:
        if r["kind"] == "lease" or r.get("leased") or r["left_seconds"] > within:
            continue
        key = f"{r['kind']}:{r['name']}"
        if said.get(key) != r["end"]:
            said[key] = r["end"]
            new.append(r)
    if present is not None:
        for k in [k for k in said if k.startswith("node:") and k[5:] not in present]:
            del said[k]
    return new


def present_nodes(state: Path) -> set[str]:
    b = state / "bundles"
    return {p.name for p in b.iterdir() if p.is_dir()} if b.is_dir() else set()


def describe(r: dict) -> str:
    what = {"ca": f"the mesh's {r['name']} CA", "node": f"{r['name']}'s mesh certificate", "lease": f"{r['name']}'s lease"}[r["kind"]]
    when = "expired at" if r["left_seconds"] <= 0 else "expires at"
    return f"{what} {when} {r['ends']} ({left(r['left_seconds'])})"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["list", "warn"])
    ap.add_argument("--state", required=True)
    ap.add_argument("--nebula-cert", required=True)
    ap.add_argument("--leases-file", default="", help="admission.py leases --json; none: no leases")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--within", type=int, default=WARN_SECONDS)
    ap.add_argument("--said-file", default="", help="warn: where what was said is kept (by hand; the tick keeps its own in the ledger)")
    a = ap.parse_args(argv)
    leases = []
    if a.leases_file:
        try:
            leases = json.loads(Path(a.leases_file).read_text() or "[]")
        except (OSError, ValueError):
            print("expiries: the leases could not be read; listing certificates only", file=sys.stderr)
    rows = collect(Path(a.state), a.nebula_cert, leases, int(time.time()))
    if a.cmd == "warn":
        f = Path(a.said_file) if a.said_file else None
        try:
            said = json.loads(f.read_text()) if f else {}
        except (OSError, ValueError):
            said = {}
        for r in warn(rows, said, a.within, present_nodes(Path(a.state))):
            print(describe(r))
        if f:
            import os
            import tempfile
            f.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(f.parent), prefix=".said-")   # 0600, never a fixed name two writers share
            with os.fdopen(fd, "w") as w:
                json.dump(said, w, sort_keys=True)
            os.replace(tmp, f)
        return 0
    if a.json:
        print(json.dumps(rows, sort_keys=True))
        return 0
    print(f"{'KIND':<6} {'NAME':<20} {'ENDS':<21} LEFT")
    for r in rows:
        print(f"{r['kind']:<6} {r['name']:<20} {r['ends']:<21} {left(r['left_seconds'])}")
    soon = [r for r in rows if r["left_seconds"] <= a.within and r["kind"] != "lease" and not r.get("leased")]
    if soon:
        print(f"{len(soon)} certificate(s) within {left(a.within)}: renew them before the end (leases end as the pool decides)",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
