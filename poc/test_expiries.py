#!/usr/bin/env python3
"""poc/expiries.py (#162): what expires and when, soonest first, and the tick's warning a day ahead, once per end. A stub nebula-cert
prints what the real one does (`print -json`: a pretty-printed list) for a .crt that holds only its notAfter."""
from __future__ import annotations

import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import admission  # noqa: E402
import expiries  # noqa: E402

NOW = 1_800_000_000   # 2027-01-15T08:00:00Z
STUB = '''#!/usr/bin/env python3
import json, sys
path = sys.argv[sys.argv.index("-path") + 1]
after = open(path).read().strip()
if after == "garbage":
    sys.exit(1)
print(json.dumps([{"details": {"notAfter": after, "name": "x"}}], indent=2))
'''


def at(seconds_from_now: int) -> str:
    return expiries.iso(NOW + seconds_from_now)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="expiries-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state = self.tmp / "state"
        cache = self.tmp / "cache"
        cache.mkdir()
        self.nc = cache / "nebula-cert"
        self.nc.write_text(STUB)
        self.nc.chmod(self.nc.stat().st_mode | stat.S_IEXEC)

    def cert(self, rel: str, after: str) -> None:
        p = self.state / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(after + "\n")


class Collect(Base):
    def test_cas_nodes_and_leases_soonest_first(self):
        self.cert("ca/ca.crt", at(365 * 86400))
        self.cert("ca-pool/ca.crt", at(364 * 86400))
        self.cert("bundles/lh/host.crt", at(15 * 86400))
        self.cert("bundles/romero/host.crt", at(2 * 3600))
        self.cert("bundles/hostpc/host.crt", at(-60))            # already past: listed, as expired
        rows = expiries.collect(self.state, str(self.nc), [{"name": "romero", "end": NOW + 3600}], NOW)
        self.assertEqual([(r["kind"], r["name"]) for r in rows],
                         [("node", "hostpc"), ("lease", "romero"), ("node", "romero"), ("node", "lh"), ("ca", "pool"), ("ca", "persistent")])
        self.assertEqual(rows[0]["left_seconds"], -60)
        self.assertEqual(expiries.describe(rows[0]), f"hostpc's mesh certificate expired at {at(-60)} (expired)")
        self.assertEqual(expiries.describe(rows[2]), f"romero's mesh certificate expires at {at(7200)} (2h00m)")

    def test_an_unreadable_certificate_or_a_bundle_without_one_is_left_out(self):
        self.cert("bundles/a/host.crt", "garbage")
        (self.state / "bundles" / "b").mkdir(parents=True)
        self.cert("bundles/c/host.crt", at(100))
        self.assertEqual([r["name"] for r in expiries.collect(self.state, str(self.nc), [], NOW)], ["c"])

    def test_the_command_lists_text_and_json_and_reads_leases_from_a_file(self):
        self.cert("bundles/cp/host.crt", at(3 * 86400 + 3600))
        lf = self.tmp / "leases.json"
        lf.write_text(json.dumps([{"name": "alice", "end": 2_000_000_000}]))
        import contextlib, io
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(expiries.main(["list", "--state", str(self.state), "--nebula-cert", str(self.nc), "--leases-file", str(lf),
                                            "--json"]), 0)
        self.assertEqual({r["name"] for r in json.loads(out.getvalue())}, {"cp", "alice"})


class Warn(Base):
    def test_once_per_end_a_renewal_is_warned_again_leases_never_a_gone_node_forgotten(self):
        said = self.tmp / "said.json"
        self.cert("bundles/romero/host.crt", at(3600))
        self.cert("bundles/far/host.crt", at(30 * 86400))
        rows = lambda: expiries.collect(self.state, str(self.nc), [{"name": "romero", "end": NOW + 60}], NOW)  # noqa: E731
        self.assertEqual([r["name"] for r in expiries.warn(rows(), said, 86400)], ["romero"], "the lease is admission's")
        self.assertEqual(expiries.warn(rows(), said, 86400), [], "said once")
        self.cert("bundles/romero/host.crt", at(7200))                       # renewed (a new end), still close: said again
        self.assertEqual([r["name"] for r in expiries.warn(rows(), said, 86400)], ["romero"])
        shutil.rmtree(self.state / "bundles" / "romero")
        expiries.warn(rows(), said, 86400)
        self.assertNotIn("node:romero", json.loads(said.read_text()))


class Tick(Base):
    """admission.cert_warnings: what the tick does, with EMESH_CACHE pointing at the stub."""

    def test_the_tick_emits_expiring_for_a_certificate_once_and_never_fails(self):
        self.cert("bundles/hostpc/host.crt", at(3600))
        (self.state / "admission").mkdir(parents=True)
        events = []
        led = Namespace(now=NOW, events=Namespace(emit=lambda *a, **kw: events.append((a, kw))))
        a = Namespace(state=str(self.state / "admission"), mesh=str(self.tmp / "nowhere" / "mesh"))
        os.environ["EMESH_CACHE"] = str(self.nc.parent)
        self.addCleanup(os.environ.pop, "EMESH_CACHE", None)
        self.assertEqual(admission.cert_warnings(a, {}, led), 1)
        self.assertEqual(admission.cert_warnings(a, {}, led), 0)
        (kind, summary, name, _ip), extra = events[0]
        self.assertEqual((kind, name, extra["what"]), ("expiring", "hostpc", "node"))
        self.assertIn("hostpc's mesh certificate expires at", summary)
        self.assertEqual(admission.cert_warnings(Namespace(state=str(self.state / "admission"), mesh=None), {}, led), 0)
        self.nc.write_text("#!/bin/sh\nexit 3\n")                            # a broken nebula-cert: nothing said, the tick goes on
        self.cert("bundles/other/host.crt", at(60))
        self.assertEqual(admission.cert_warnings(a, {"cert_warning_seconds": 86400}, led), 0)


if __name__ == "__main__":
    unittest.main()
