#!/usr/bin/env python3
"""Renew a node's mesh certificate in place (#163, part of #161): the same key, the same name, networks and groups, a new end.

    renew.py sign --state <EMESH_STATE> --nebula-cert <path> --name <node> --duration <nebula duration, e.g. 168h>

The host already keeps every node's certificate (`bundles/<name>/host.crt`, public). Its public key is in it, so the host signs that
same key again with the CA that issued it (`nebula-cert sign -in-pub`): no key is made, none moves, the node keeps its own. The old
certificate is kept as `host.crt.<its end>` (rollback: put it back). Refused: a node on the blocklist (revoked, expelled), and a pool
certificate (public CA), whose end is its lease's: extending a lease is its own decision, not a renewal.

Prints one line: `renewed <name>: <old end> -> <new end>`. Exit 0 renewed; 2 bad arguments; 3 refused or not found; 4 nebula-cert
failed or the new certificate did not match (nothing was replaced). Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PUB_PEM = "NEBULA X25519 PUBLIC KEY"   # what `nebula-cert keygen -out-pub` writes for the default curve


class RenewError(Exception):
    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code


def show(nc: str, path: Path) -> list[dict]:
    r = subprocess.run([nc, "print", "-json", "-path", str(path)], capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        raise RenewError(4, f"nebula-cert could not read {path.name}: {r.stderr.strip()[:200]}")
    data = json.loads(r.stdout)
    return data if isinstance(data, list) else [data]


def key_of(cert: dict) -> tuple[str, str]:
    """(public key hex, curve): at the top for a v2 certificate, under details for a v1."""
    d = cert.get("details") or {}
    return cert.get("publicKey") or d.get("publicKey") or "", cert.get("curve") or d.get("curve") or ""


def pub_pem(cert: dict) -> str:
    key, curve = key_of(cert)
    if curve != "CURVE25519":
        raise RenewError(3, f"only CURVE25519 keys are renewed here, not {curve or 'an unknown curve'}")
    raw = bytes.fromhex(key)
    if len(raw) != 32:
        raise RenewError(4, "the certificate's public key is not 32 bytes")
    return f"-----BEGIN {PUB_PEM}-----\n{base64.b64encode(raw).decode()}\n-----END {PUB_PEM}-----\n"


def renew(state: Path, nc: str, name: str, duration: str) -> tuple[str, str]:
    b = state / "bundles" / name
    crt = b / "host.crt"
    if not crt.is_file():
        raise RenewError(3, f"no bundle for {name} (mesh host players)")
    old = show(nc, crt)[0]
    try:
        blocked = set((state / "blocklist").read_text().split())
    except OSError:
        blocked = set()
    if old.get("fingerprint") in blocked:
        raise RenewError(3, f"{name}'s certificate is on the blocklist (revoked or expelled): it is not renewed")
    issuer = (old.get("details") or {}).get("issuer", "")
    cad = None
    for d in ("ca", "ca-pool"):
        if (state / d / "ca.crt").is_file() and any(c.get("fingerprint") == issuer for c in show(nc, state / d / "ca.crt")):
            cad = state / d
    if cad is None:
        raise RenewError(3, f"{name}'s certificate was issued by no CA of this host")
    if cad.name == "ca-pool":
        raise RenewError(3, f"{name} has a pool place: its certificate ends with its lease, which a renewal does not extend")
    d = old["details"]
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        (t / "host.pub").write_text(pub_pem(old))
        args = [nc, "sign", "-ca-crt", str(cad / "ca.crt"), "-ca-key", str(cad / "ca.key"), "-name", d["name"],
                "-networks", ",".join(d.get("networks") or []), "-duration", duration, "-in-pub", str(t / "host.pub"),
                "-out-crt", str(t / "host.crt")]
        if d.get("groups"):
            args += ["-groups", ",".join(d["groups"])]
        if d.get("unsafeNetworks"):
            args += ["-unsafe-networks", ",".join(d["unsafeNetworks"])]
        r = subprocess.run(args, capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            raise RenewError(4, f"nebula-cert sign failed: {r.stderr.strip()[:300]}")
        new = show(nc, t / "host.crt")[0]
        nd = new["details"]
        same = (key_of(new)[0] == key_of(old)[0] != "", nd["name"] == d["name"], sorted(nd.get("networks") or []) == sorted(d.get("networks") or []),
                sorted(nd.get("groups") or []) == sorted(d.get("groups") or []), nd.get("issuer") == issuer)
        if not all(same):
            raise RenewError(4, "the new certificate does not carry the same key, name, networks, groups and issuer: nothing replaced")
        if nd["notAfter"] <= d["notAfter"]:   # RFC 3339 in UTC from the same nebula-cert: they compare as text
            raise RenewError(3, f"{name}'s certificate already ends {d['notAfter']}, not before {nd['notAfter']}: a renewal never shortens "
                                f"it; ask for a longer --for")
        shutil.copy2(crt, b / f"host.crt.{d['notAfter'].replace(':', '')}")   # rollback: put this one back
        fd, part = tempfile.mkstemp(dir=str(b), prefix=".host.crt.")
        os.close(fd)
        shutil.copyfile(t / "host.crt", part)
        os.chmod(part, 0o644)
        os.replace(part, crt)
    return d["notAfter"], nd["notAfter"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["sign"])
    ap.add_argument("--state", required=True)
    ap.add_argument("--nebula-cert", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--duration", default="168h")
    a = ap.parse_args(argv)
    if not a.name or "/" in a.name or a.name.startswith("."):
        print("renew: a node's name", file=sys.stderr)
        return 2
    try:
        before, after = renew(Path(a.state), a.nebula_cert, a.name, a.duration)
    except RenewError as e:
        print(f"renew: {e}", file=sys.stderr)
        return e.code
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as e:
        print(f"renew: {e}", file=sys.stderr)
        return 4
    print(f"renewed {a.name}: {before} -> {after}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
