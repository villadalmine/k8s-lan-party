#!/usr/bin/env python3
"""poc/renew.py (#163): a node's same key signed again for a new end, with the CA that issued it; the old certificate kept; a pool
place, a blocklisted node and a stranger's certificate refused; nothing replaced when the new one does not match. A stub nebula-cert
keeps certificates as JSON (`print -json` prints the file; `sign` writes one from its flags and the public key's PEM). The real
binary was run against the same flow (docs: PR #163) and the lab proves it (poc-doom DM43)."""
from __future__ import annotations

import base64
import json
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import renew  # noqa: E402

STUB = r'''#!/usr/bin/env python3
import base64, json, os, sys
a = sys.argv[1:]
def opt(k):
    return a[a.index(k) + 1] if k in a else None
if a[0] == "print":
    print(open(opt("-path")).read()); sys.exit(0)
if a[0] == "sign":
    ca = json.loads(open(opt("-ca-crt")).read())[0]
    pem = open(opt("-in-pub")).read().splitlines()
    key = base64.b64decode(pem[1]).hex()
    if os.environ.get("STUB_EVIL"):
        key = "ff" * 32
    hours = int(opt("-duration").rstrip("h"))
    cert = {"curve": "CURVE25519", "fingerprint": "fp-new-" + opt("-name"), "publicKey": key, "version": 2,
            "details": {"name": opt("-name"), "networks": opt("-networks").split(","), "groups": (opt("-groups") or "").split(",") if opt("-groups") else [],
                        "issuer": ca["fingerprint"], "isCa": False, "notBefore": "2027-01-15T08:00:00Z",
                        "notAfter": "2027-01-%02dT08:00:00Z" % (15 + hours // 24), "unsafeNetworks": None}}
    open(opt("-out-crt"), "w").write(json.dumps([cert]))
    sys.exit(0)
sys.exit(1)
'''
KEY = "0498b07df4a41601" * 4


class Renew(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="renew-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state = self.tmp / "state"
        self.nc = self.tmp / "nebula-cert"
        self.nc.write_text(STUB)
        self.nc.chmod(self.nc.stat().st_mode | stat.S_IEXEC)
        for d, fp in (("ca", "fp-persistent"), ("ca-pool", "fp-pool")):
            (self.state / d).mkdir(parents=True)
            (self.state / d / "ca.crt").write_text(json.dumps([{"fingerprint": fp, "details": {"isCa": True}}]))
            (self.state / d / "ca.key").write_text("ca key")

    def node(self, name: str, issuer: str = "fp-persistent", groups=("friends",), key: str = KEY) -> Path:
        b = self.state / "bundles" / name
        b.mkdir(parents=True)
        (b / "host.crt").write_text(json.dumps([{"curve": "CURVE25519", "fingerprint": f"fp-{name}", "publicKey": key, "version": 2,
                                                 "details": {"name": name, "networks": ["10.77.0.5/24"], "groups": list(groups),
                                                             "issuer": issuer, "isCa": False, "notBefore": "2027-01-15T06:00:00Z",
                                                             "notAfter": "2027-01-15T08:00:00Z", "unsafeNetworks": None}}]))
        return b

    def test_the_same_key_name_networks_and_groups_a_new_end_the_old_one_kept(self):
        b = self.node("romero")
        before, after = renew.renew(self.state, str(self.nc), "romero", "48h")
        self.assertEqual((before, after), ("2027-01-15T08:00:00Z", "2027-01-17T08:00:00Z"))
        new = json.loads((b / "host.crt").read_text())[0]
        self.assertEqual((new["publicKey"], new["details"]["name"], new["details"]["networks"], new["details"]["groups"]),
                         (KEY, "romero", ["10.77.0.5/24"], ["friends"]))
        self.assertEqual(new["details"]["issuer"], "fp-persistent")
        self.assertEqual(json.loads((b / "host.crt.2027-01-15T080000Z").read_text())[0]["fingerprint"], "fp-romero", "rollback kept")
        self.assertFalse((b / "host.key").exists(), "no key is made")

    def test_the_public_key_pem_is_what_nebula_cert_keygen_writes(self):
        pem = renew.pub_pem({"curve": "CURVE25519", "publicKey": KEY}).splitlines()
        self.assertEqual((pem[0], pem[2]), ("-----BEGIN NEBULA X25519 PUBLIC KEY-----", "-----END NEBULA X25519 PUBLIC KEY-----"))
        self.assertEqual(base64.b64decode(pem[1]).hex(), KEY)
        with self.assertRaises(renew.RenewError):
            renew.pub_pem({"curve": "P256", "publicKey": KEY})
        v1 = {"details": {"curve": "CURVE25519", "publicKey": KEY}}                # a v1 certificate keeps them under details
        self.assertEqual(base64.b64decode(renew.pub_pem(v1).splitlines()[1]).hex(), KEY)

    def test_a_renewal_never_shortens_a_certificate(self):
        b = self.node("lh", groups=("lighthouse",))
        old = (b / "host.crt").read_text()
        with self.assertRaises(renew.RenewError) as e:
            renew.renew(self.state, str(self.nc), "lh", "0h")   # the stub's 0 h ends 2027-01-15T08:00:00Z: not later than now's end
        self.assertEqual(e.exception.code, 3)
        self.assertIn("never shortens", str(e.exception))
        self.assertEqual((b / "host.crt").read_text(), old)
        self.assertEqual(sorted(p.name for p in b.iterdir()), ["host.crt"])

    def test_refused_a_pool_place_a_blocklisted_node_a_stranger_and_no_bundle(self):
        self.node("pooly", issuer="fp-pool", groups=("public",))
        self.node("revoked")
        (self.state / "blocklist").write_text("fp-revoked\n")
        self.node("stranger", issuer="fp-someone-else")
        for name, word in (("pooly", "pool place"), ("revoked", "blocklist"), ("stranger", "no CA"), ("nobody", "no bundle")):
            with self.assertRaises(renew.RenewError) as e:
                renew.renew(self.state, str(self.nc), name, "24h")
            self.assertEqual(e.exception.code, 3, name)
            self.assertIn(word, str(e.exception), name)

    def test_nothing_is_replaced_when_the_new_certificate_carries_another_key(self):
        import os
        b = self.node("romero")
        old = (b / "host.crt").read_text()
        os.environ["STUB_EVIL"] = "1"
        self.addCleanup(os.environ.pop, "STUB_EVIL", None)
        with self.assertRaises(renew.RenewError) as e:
            renew.renew(self.state, str(self.nc), "romero", "24h")
        self.assertEqual(e.exception.code, 4)
        self.assertEqual((b / "host.crt").read_text(), old)
        self.assertEqual(sorted(p.name for p in b.iterdir()), ["host.crt"])

    def test_the_command_says_what_it_did_and_refuses_a_path_for_a_name(self):
        import contextlib
        import io
        self.node("hostpc", groups=("own", "control-plane"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(renew.main(["sign", "--state", str(self.state), "--nebula-cert", str(self.nc), "--name", "hostpc",
                                         "--duration", "24h"]), 0)
        self.assertEqual(out.getvalue().strip(), "renewed hostpc: 2027-01-15T08:00:00Z -> 2027-01-16T08:00:00Z")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(renew.main(["sign", "--state", str(self.state), "--nebula-cert", str(self.nc), "--name", "../ca"]), 2)


if __name__ == "__main__":
    unittest.main()
