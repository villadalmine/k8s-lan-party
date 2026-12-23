"""A game meant to last is not a suite's to delete (2026-12-23: a lab that inherited its EMESH_STATE wiped its CA)."""
import os
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

POC = Path(__file__).resolve().parents[1] / "poc"


class TestKept(unittest.TestCase):
    def run_it(self, script, state, tools):
        env = {**os.environ, "EMESH_STATE": str(state), "PATH": f"{tools}:{os.environ['PATH']}", "RUNTIME": "incus"}
        return subprocess.run(["bash", str(POC / script)], env=env, capture_output=True, text=True, timeout=60)

    def test_no_suite_and_no_down_touches_a_kept_state(self):
        with tempfile.TemporaryDirectory() as d:
            state, tools = Path(d) / "state", Path(d) / "bin"
            (state / "ca").mkdir(parents=True)
            tools.mkdir()
            (state / "ca/ca.key").write_text("key")
            (state / "keep").touch()
            for t in ("incus", "docker", "kind"):   # whatever would delete a machine says so
                (tools / t).write_text(f'#!/bin/sh\necho "{t} $*" >>{d}/called\n')
                (tools / t).chmod(0o755)
            for script in ("vm/down.sh", "down.sh", "poc-doom.sh", "poc-pool.sh", "poc-participants.sh", "vm/poc-vm.sh"):
                r = self.run_it(script, state, tools)
                self.assertEqual(r.returncode, 3, f"{script}: {r.stdout[-300:]} {r.stderr[-300:]}")
                self.assertEqual((state / "ca/ca.key").read_text(), "key", script)
                self.assertFalse((Path(d) / "called").exists(), script)

    def test_the_machines_of_a_kept_project_stay_too(self):   # EMESH_STATE unset, the project's name still in the shell
        with tempfile.TemporaryDirectory() as d:
            state, tools = Path(d) / "state", Path(d) / "bin"
            state.mkdir()
            tools.mkdir()
            (tools / "incus").write_text(f'#!/bin/sh\n[ "$*" = "project get mygame user.emesh-keep" ] && echo true || echo "$*" >>{d}/called\n')
            (tools / "incus").chmod(0o755)
            for script in ("vm/down.sh", "down.sh", "poc-doom.sh"):
                with unittest.mock.patch.dict(os.environ, {"INCUS_PROJECT": "mygame"}):
                    r = self.run_it(script, state, tools)
                self.assertEqual(r.returncode, 3, f"{script}: {r.stdout[-300:]} {r.stderr[-300:]}")
                self.assertFalse((Path(d) / "called").exists(), script)

    def test_golden_only_checks_and_runs_on_a_kept_game(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "keep").touch()
            lib = '. "$1"; echo sourced'
            for name, rc in (("poc-golden.sh", 0), ("poc-host.sh", 3)):
                r = subprocess.run(["bash", "-c", lib, name, str(POC / "lib.sh")], env={**os.environ, "EMESH_STATE": d}, capture_output=True, text=True, timeout=60)
                self.assertEqual(r.returncode, rc, name + r.stderr[-300:])

    def test_a_state_of_no_consequence_is_deleted_as_ever(self):
        with tempfile.TemporaryDirectory() as d:
            state, tools = Path(d) / "state", Path(d) / "bin"
            state.mkdir()
            tools.mkdir()
            (tools / "incus").write_text("#!/bin/sh\n")
            (tools / "incus").chmod(0o755)
            self.assertEqual(self.run_it("vm/down.sh", state, tools).returncode, 0)
            self.assertFalse(state.exists())


if __name__ == "__main__":
    unittest.main()
