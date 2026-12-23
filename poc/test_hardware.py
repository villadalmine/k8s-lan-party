"""What a machine declares and what the host reads of it (#139): with a stub nvidia-smi and kubectl, no cluster and no GPU."""
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("hardware", HERE / "hardware.py")
hw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hw)


def node(name="alice", labels=None, **alloc):
    return {"metadata": {"name": name, "labels": labels or {}}, "status": {"allocatable": {"cpu": "4", "memory": "8000000Ki", **alloc}}}


class TestRead(unittest.TestCase):
    def test_cpu_and_memory_are_the_kubelets_and_the_gpu_the_owners_word(self):
        m = hw.machine(node(labels={hw.GPU: "Tesla-P4", hw.GPU_MIB: "7680", hw.GPU_COUNT: "1"}, cpu="3500m"))
        self.assertEqual((m["cpu_millicores"], m["memory_mib"], m["gpu"], m["gpu_mib"], m["gpus"], m["gpu_for_pods"]), (3500, 7812, "Tesla-P4", 7680, 1, 0))
        self.assertEqual(hw.machine(node(labels={hw.GPU: "Tesla-T4"}, **{"nvidia.com/gpu": "1"}))["gpu_for_pods"], 1)
        self.assertEqual(hw.machine(node())["gpu"], "")

    def test_a_label_is_written_by_somebody_elses_machine(self):
        for bad in ("a b", "x\ny", "<b>", "", "-x", "y" * 64):
            self.assertEqual(hw.machine(node(labels={hw.GPU: bad, hw.GPU_MIB: "7680"}))["gpu"], "", bad)
        for bad in ("-1", "9" * 12, "1e9", "many", "99999999"):
            self.assertEqual(hw.machine(node(labels={hw.GPU: "T4", hw.GPU_MIB: bad}))["gpu_mib"], 0, bad)
        self.assertEqual(hw.machine({})["cpu_millicores"], 0)

    def test_the_table_and_the_json(self):
        nodes = json.dumps({"items": [node("zed"), node("alice", {hw.GPU: "Tesla-P4", hw.GPU_MIB: "7680", hw.GPU_COUNT: "2"})]})
        run = lambda *a, text=nodes: subprocess.run(["python3", str(HERE / "hardware.py"), *a], input=text, capture_output=True, text=True)
        lines = run().stdout.splitlines()
        self.assertTrue(lines[1].startswith("alice") and "2 x Tesla-P4, 7680 MiB (no pod can use it" in lines[1], lines)
        self.assertTrue(lines[2].startswith("zed") and lines[2].endswith("-"), lines)
        self.assertEqual([m["name"] for m in json.loads(run("--json").stdout)], ["alice", "zed"])
        self.assertEqual(run(text="no").returncode, 2)


@unittest.skipUnless(os.path.exists("/bin/sh"), "needs sh")
class TestDeclare(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        self.kl = self.d / "kubelet.kubeconfig"
        self.kl.write_text("x")

    def declare(self, smi=None, who="system:node:alice", label_rc=0, kl=None, client="k3s", wsl=False):
        tools = {client: ("shift\n" if client == "k3s" else "") + f'case "$*" in *whoami*) printf %s "{who}" ;; *) shift 2; printf "%s\\n" "$@" >{self.d}/said; exit {label_rc} ;; esac'}
        # always a stub: the machine that runs the tests may have an nvidia-smi of its own
        if client == "k3s":
            tools["kubectl"] = "echo 'unknown command whoami' >&2; exit 1"   # an old one
        else:
            tools["k3s"] = "echo 'No help topic for kubectl' >&2; exit 3"   # the k3s image: only its link `kubectl` works (poc-join J18 on docker)
        tools["nvidia-smi"] = "exit 9" if smi is None else f"printf '%s' '{smi}'"
        shutil.rmtree(self.d / "bin", True)
        (self.d / "bin").mkdir()
        for t, body in tools.items():
            (self.d / "bin" / t).write_text(f"#!/bin/sh\n{body}\n")
            (self.d / "bin" / t).chmod(0o755)
        (self.d / "said").unlink(missing_ok=True)
        if wsl:   # where sudo does not look
            (self.d / "bin/nvidia-smi").rename(self.d / "wsl-smi")
        r = subprocess.run(["/bin/sh", str(HERE / "edge-mesh"), "hardware"], capture_output=True, text=True,
                           env={"PATH": f"{self.d / 'bin'}:/usr/bin:/bin", "EDGE_MESH_KUBELET_CONFIG": str(kl or self.kl),
                                "EDGE_MESH_WSL_SMI": str(self.d / "wsl-smi")})
        said = (self.d / "said").read_text().splitlines() if (self.d / "said").exists() else []
        return r.returncode, r.stdout + r.stderr, said

    def test_a_gpu_is_declared_on_its_own_node(self):
        rc, out, said = self.declare("Tesla P4, 7680\n")
        self.assertEqual((rc, said), (0, ["label", "node", "alice", "--overwrite", "edge-mesh.io/gpu=Tesla-P4", "edge-mesh.io/gpu-mib=7680", "edge-mesh.io/gpu-count=1"]))
        self.assertIn("GPU Tesla-P4, 7680 MiB; the host sees this", out)

    def test_with_the_k3s_images_kubectl_and_in_wsl(self):
        self.assertEqual(self.declare("Tesla P4, 7680\n", client="kubectl")[2][4], "edge-mesh.io/gpu=Tesla-P4")
        if not shutil.which("nvidia-smi", path="/usr/bin:/bin"):
            self.assertEqual(self.declare("Tesla P4, 7680\n", wsl=True)[2][4], "edge-mesh.io/gpu=Tesla-P4")

    def test_a_card_that_shares_the_memory(self):
        rc, out, said = self.declare("NVIDIA GB10, [N/A]\n")
        self.assertEqual((rc, said[4:]), (0, ["edge-mesh.io/gpu=NVIDIA-GB10", "edge-mesh.io/gpu-mib-", "edge-mesh.io/gpu-count=1"]))
        self.assertIn("its memory not said", out)

    def test_of_several_the_one_with_the_most_memory(self):
        _, out, said = self.declare("Quadro M4000, 8192\nTesla P4, 7680\n")
        self.assertEqual(said[-3:], ["edge-mesh.io/gpu=Quadro-M4000", "edge-mesh.io/gpu-mib=8192", "edge-mesh.io/gpu-count=2"])
        self.assertIn("2 GPUs", out)

    def test_none_takes_an_old_declaration_away(self):
        for smi in (None, "", "NVIDIA-SMI has failed because it could not talk to the driver", "No devices were found"):
            rc, out, said = self.declare(smi)
            self.assertEqual((rc, said[-3:]), (0, ["edge-mesh.io/gpu-", "edge-mesh.io/gpu-mib-", "edge-mesh.io/gpu-count-"]), smi)
            self.assertIn("no NVIDIA GPU", out)

    def test_a_strange_name_is_still_a_label(self):
        _, _, said = self.declare("NVIDIA RTX (TM) $(id) 6000/Ada " + "x" * 80 + ", 49140\n")
        self.assertRegex(said[4], r"^edge-mesh\.io/gpu=[A-Za-z0-9][A-Za-z0-9._-]{0,61}[A-Za-z0-9]$")

    def test_what_fails_says_what_to_run(self):
        self.assertEqual(self.declare("Tesla P4, 7680\n", who="alice")[0], 3)
        rc, out, _ = self.declare("Tesla P4, 7680\n", label_rc=1)
        self.assertEqual(rc, 3)
        self.assertIn("sudo edge-mesh hardware", out)
        self.assertEqual(self.declare(kl="/nowhere")[0], 2)


if __name__ == "__main__":
    unittest.main()
