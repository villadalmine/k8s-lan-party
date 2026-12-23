"""examples/gcp/rent-gpu.sh against a fake gcloud: nothing is rented without --yes-spend, and the machine is given back whatever happens."""
import base64, gzip, os, subprocess, tempfile, unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "examples/gcp/rent-gpu.sh"
FAKE = r'''#!/bin/bash
d=$(dirname "$0"); echo "$*" >>"$d/calls"
case "$*" in
  *"instances list"*) [ -z "${BROKEN:-}" ] || exit 1; [ ! -e "$d/vm" ] || echo "k8slp-gpu zone-a RUNNING" ;;
  *"disks list"*) ;;
  *"instances create"*) [ -z "${NOSTOCK:-}" ] || { echo "ZONE_RESOURCE_POOL_EXHAUSTED" >&2; exit 1; }; touch "$d/vm" ;;
  *"instances delete"*) rm -f "$d/vm" ;;
  *get-serial-port-output*) cat "$d/serial" ;;
esac
'''


class RentGpu(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        (self.d / "gcloud").write_text(FAKE)
        (self.d / "gcloud").chmod(0o755)
        (self.d / "sleep").write_text("#!/bin/sh\n")
        (self.d / "sleep").chmod(0o755)
        self.serial("K8SLP gpu Tesla T4\r\nK8SLP json " + base64.b64encode(gzip.compress(b'{"tries": 20}')).decode() + "\r\nK8SLP end\r\n")

    def serial(self, text):
        (self.d / "serial").write_text(text)

    def rent(self, *args, **env):
        e = {**os.environ, "PATH": f"{self.d}:{os.environ['PATH']}", "PROJECT": "p", "OUT": str(self.d / "out"), **env}
        return subprocess.run(["bash", str(SCRIPT), *args], env=e, capture_output=True, text=True, timeout=60)

    def calls(self):
        return (self.d / "calls").read_text() if (self.d / "calls").exists() else ""

    def test_nothing_is_rented_unasked(self):
        self.assertEqual(self.rent("run").returncode, 2)
        self.assertIn("at most about", self.rent("plan").stdout)
        self.assertEqual(self.rent("plan", MINUTES="600").returncode, 2)
        self.assertNotIn("create", self.calls())

    def test_measured_and_given_back(self):
        r = self.rent("run", "--yes-spend")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("gpu Tesla T4", r.stdout)
        self.assertIn("OK: nothing left", r.stdout.split("giving it back")[1])
        self.assertEqual((self.d / "out/lines.json").read_text(), '{"tries": 20}')
        create = next(c for c in self.calls().splitlines() if "instances create" in c)
        for limit in ("--provisioning-model=SPOT", "--max-run-duration=40m", "--instance-termination-action=DELETE", "--no-service-account"):
            self.assertIn(limit, create)

    def test_given_back_after_a_failure(self):
        self.serial("no model\r\nK8SLP end\r\n")
        r = self.rent("run", "--yes-spend")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((self.d / "vm").exists())
        self.assertNotEqual(self.rent("run", "--yes-spend", NOSTOCK="1").returncode, 0)

    def test_left_never_guesses(self):
        self.assertEqual(self.rent("left").returncode, 0)
        (self.d / "vm").touch()
        self.assertEqual(self.rent("left").returncode, 1)
        r = self.rent("left", BROKEN="1")
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("nothing left", r.stdout)


if __name__ == "__main__":
    unittest.main()
