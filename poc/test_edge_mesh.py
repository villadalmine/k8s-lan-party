"""`edge-mesh kubectl`: the error matrix's messages and exit codes (DESIGN.md section 14.1, rows 6-9 and 11) with a stub kubectl and a
stub `ip`, so every row is checked without a cluster. `make poc-pool` checks the same rows against a real one."""
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
EDGE = HERE / "edge-mesh"
SH = "/bin/sh" if os.path.exists("/bin/sh") else shutil.which("sh")   # not one an app puts first in PATH
KUBECONFIG = "apiVersion: v1\nkind: Config\ncontexts:\n- name: alice\n  context:\n    cluster: edge-mesh\n    namespace: play-alice\n"
RBAC = ('Error from server (Forbidden): pods is forbidden: User "system:serviceaccount:play-alice:user" cannot list resource "pods" '
        'in API group "" in the namespace "play-bob"')
QUOTA = ('Error from server (Forbidden): error when creating "STDIN": pods "big" is forbidden: exceeded quota: pool, requested: '
         'limits.cpu=1, used: limits.cpu=200m, limited: limits.cpu=1')
PSA = ('Error from server (Forbidden): error when creating "STDIN": pods "root" is forbidden: violates PodSecurity "restricted:latest": '
       'privileged')


@unittest.skipUnless(SH and os.name == "posix", "needs sh on Linux or macOS")
class KubectlWrapperTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        b = self.tmp / "bin"
        b.mkdir()
        (b / "ip").write_text('#!/bin/sh\n[ "$STUB_NEBULA" = up ] && echo "    inet 10.77.0.5/24 scope global nebula1"\nexit 0\n')
        (b / "kubectl").write_text('#!/bin/sh\necho "kubectl $* with $KUBECONFIG"\n[ -z "$STUB_ERR" ] || echo "$STUB_ERR" >&2\n'
                                   'exit "${STUB_RC:-0}"\n')
        for f in b.iterdir():
            f.chmod(0o755)
        self.kc = self.tmp / "kubeconfig"
        self.kc.write_text(KUBECONFIG)

    def run_it(self, err="", rc=0, nebula="up", kc=None):
        env = {"PATH": f"{self.tmp / 'bin'}:/usr/bin:/bin", "KUBECONFIG": str(kc or self.kc), "STUB_NEBULA": nebula,
               "STUB_ERR": err, "STUB_RC": str(rc)}
        r = subprocess.run([SH, str(HERE / "edge-mesh"), "kubectl", "get", "pods"], env=env, capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr

    def test_success_passes_through(self):
        code, out, err = self.run_it()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"kubectl get pods with {self.kc}\n")

    def test_row_6_nebula_down(self):
        code, out, err = self.run_it(nebula="down")
        self.assertEqual(code, 10)
        self.assertEqual(out, "")   # kubectl never ran: it would only time out
        self.assertIn("edge-mesh: Nebula is down (nebula1 has no address), so the cluster cannot be reached; run: sudo edge-mesh start", err)

    def test_row_7_ca_mismatch(self):
        code, _, err = self.run_it("Unable to connect to the server: tls: failed to verify certificate: x509: certificate signed by "
                                   "unknown authority", 1)
        self.assertEqual(code, 11)
        self.assertIn("x509: certificate signed by unknown authority", err)   # kubectl's own line stays
        self.assertIn("edge-mesh: the API's certificate is not the one your bundle pins (x509)", err)

    def test_row_8_token_ended(self):
        code, _, err = self.run_it("error: You must be logged in to the server (Unauthorized)", 1)
        self.assertEqual(code, 12)
        self.assertIn("edge-mesh: 401 Unauthorized: your access ended with your lease", err)

    def test_row_9_forbidden_outside_the_namespace(self):
        code, _, err = self.run_it(RBAC, 1)
        self.assertEqual(code, 13)
        self.assertIn("edge-mesh: forbidden (403): you may only work in your namespace play-alice", err)

    def test_row_11_quota_is_not_mistaken_for_rbac(self):
        code, _, err = self.run_it(QUOTA, 1)
        self.assertEqual(code, 14)
        self.assertIn("edge-mesh: exceeded quota in play-alice: lower the requests or delete something", err)
        self.assertNotIn("403", err)

    def test_a_policy_denial_keeps_kubectl_s_message_and_exit_code(self):
        code, _, err = self.run_it(PSA, 1)
        self.assertEqual(code, 1)
        self.assertIn('violates PodSecurity "restricted:latest"', err)
        self.assertNotIn("edge-mesh:", err)

    def test_no_kubeconfig(self):
        code, _, err = self.run_it(kc=self.tmp / "missing")
        self.assertEqual(code, 2)
        self.assertIn("edge-mesh: no kubeconfig at", err)

    def test_join_requires_user_value_and_rejects_duplicate_user(self):
        for args in (("--accept-golden-rule", "--user"),
                     ("--accept-golden-rule", "--user", "alice", "--user", "bob")):
            with self.subTest(args=args):
                r = subprocess.run([SH, str(HERE / "edge-mesh"), "join", str(self.tmp / "bundle"), *args],
                                   env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True)
                self.assertEqual(r.returncode, 2)
                self.assertIn("usage: edge-mesh join", r.stderr)


@unittest.skipUnless(SH and os.name == "posix", "needs sh on Linux or macOS")
class StartTest(unittest.TestCase):
    """#204: after a reboot, `start` brings back what `join` started, with what it left on the machine."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        for d in ("bin", "etc", "nebula", "agent", "logs", "bundle", "systemd"):
            (self.tmp / d).mkdir()
        stubs = {"id": "echo ${STUB_UID:-0}", "ping": 'exit "${STUB_PING:-0}"', "ip": 'echo "ip $*" >>"$T/calls"', "sleep": "exit 0", "nebula": 'echo "nebula $*" >>"$T/calls"; echo "$STUB_NEBULA_SAYS"',
                 "k3s": 'echo "k3s $*" >>"$T/calls"; kill $PPID', "kubectl": 'echo "${STUB_READY:-True}"', "systemctl": 'echo "systemctl $*" >>"$T/calls"'}
        for name, body in stubs.items():
            (self.tmp / "bin" / name).write_text(f"#!/bin/sh\n{body}\n")
            (self.tmp / "bin" / name).chmod(0o755)
        (self.tmp / "agent" / "client-kubelet.crt").write_text("x")
        (self.tmp / "nebula" / "host.crt").write_text("renewed")
        self.bundle("etc", "K3S_CA=K10aa\n")
        self.bundle("bundle", "K3S_TOKEN=K10bb::id.secret\nNODE_PASSWORD=hush\n")
        (self.tmp / "bundle" / "host.crt").write_text("the first one")

    def bundle(self, where, extra):
        (self.tmp / where / "join.env").write_text("K3S_URL=https://10.77.0.2:6443\nNODE_NAME=ana\nNODE_IP=10.77.0.9\nTRUST=friends\nLH_NEB=10.77.0.1\nTAINT=no\nCNI=cilium\n" + extra)

    def start(self, *args, **env):
        t = self.tmp
        (t / "calls").write_text("")
        r = subprocess.run([SH, str(EDGE), "start", *args], capture_output=True, text=True, timeout=60,
                           env={"PATH": f"{t}/bin:/usr/bin:/bin", "T": str(t), "EDGE_MESH_ETC": f"{t}/etc", "EDGE_MESH_NEBULA": f"{t}/nebula", "EDGE_MESH_AGENT": f"{t}/agent", "EDGE_MESH_LOGS": f"{t}/logs",
                                "EDGE_MESH_NEBULA_BIN": f"{t}/bin/nebula", "EDGE_MESH_SYSTEMD": f"{t}/systemd", "EDGE_MESH_UNIT": f"{t}/unit", **env})
        end = time.monotonic() + 5
        while r.returncode == 0 and "k3s agent" not in (t / "calls").read_text() and time.monotonic() < end:
            time.sleep(0.05)
        return r.returncode, r.stdout + r.stderr, (t / "calls").read_text()

    def test_it_starts_both_and_copies_nothing(self):
        rc, out, calls = self.start()
        self.assertEqual(rc, 0, out)
        self.assertIn("started: ana is Ready", out)
        self.assertIn("nebula -config /etc/nebula/config.yml", calls)
        self.assertIn("k3s agent --server https://10.77.0.2:6443 --token K10aa::ended.ended --node-name ana --node-ip 10.77.0.9", calls)
        self.assertIn("advmss 860", calls)
        self.assertNotIn("systemctl", calls)
        self.assertEqual((self.tmp / "nebula" / "host.crt").read_text(), "renewed")

    def test_an_older_join_names_its_bundle_and_no_secret_of_it_is_kept(self):
        (self.tmp / "etc" / "join.env").unlink()
        rc, out, _ = self.start()
        self.assertEqual(rc, 2)
        self.assertIn("sudo edge-mesh start <bundle-dir>", out)
        rc, out, calls = self.start(str(self.tmp / "bundle"))
        self.assertEqual(rc, 0, out)
        self.assertIn("--token K10bb::ended.ended", calls)
        kept = self.tmp / "etc" / "join.env"
        self.assertEqual(kept.stat().st_mode & 0o777, 0o600)
        self.assertNotRegex(kept.read_text(), "secret|hush")
        self.assertEqual((self.tmp / "nebula" / "host.crt").read_text(), "renewed")
        self.assertEqual(self.start()[0], 0, "and from then on by itself")

    def test_it_says_what_is_missing(self):
        for env, code, says in (({"STUB_UID": "1000"}, 2, "as root"), ({"STUB_PING": "1"}, 4, "lighthouse is not reached"),
                                ({"STUB_PING": "1", "STUB_NEBULA_SAYS": "nebula certificate for this host is expired"}, 5, "lease has ended"), ({"STUB_READY": "Unknown"}, 7, "not Ready")):
            with self.subTest(env):
                rc, out, _ = self.start(**env)
                self.assertEqual(rc, code, out)
                self.assertIn(says, out)
        (self.tmp / "agent" / "client-kubelet.crt").unlink()
        self.assertEqual(self.start()[0], 2)

    def test_at_boot_is_a_unit_only_when_asked(self):
        rc, out, calls = self.start("--at-boot")
        self.assertEqual(rc, 0, out)
        self.assertIn("systemctl enable --quiet edge-mesh.service", calls)
        unit = (self.tmp / "unit").read_text()
        self.assertIn(f"ExecStart={EDGE} start\n", unit)
        self.assertIn("RestartPreventExitStatus=2 5", unit)
        rc, out, _ = self.start("--at-boot", EDGE_MESH_SYSTEMD=str(self.tmp / "none"))
        self.assertEqual(rc, 2)
        self.assertIn("needs systemd", out)


class HouseNickname(unittest.TestCase):
    """#120: the house match is broadcast under a nickname the player chooses, never the player name; the consent says so."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        b = self.tmp / "bin"
        b.mkdir()
        (b / "ip").write_text('#!/bin/sh\necho "    inet 10.77.0.5/24 scope global nebula1"\n')
        (b / "kubectl").write_text(f'#!/bin/sh\necho "$*" >>{self.tmp}/calls\ncat >>{self.tmp}/stdin\n')
        for f in b.iterdir():
            f.chmod(0o755)
        self.kc = self.tmp / "kubeconfig"
        self.kc.write_text(KUBECONFIG)

    def party(self, *args, sh=None):
        env = {"PATH": f"{self.tmp / 'bin'}:/usr/bin:/bin", "KUBECONFIG": str(self.kc)}
        r = subprocess.run([sh or SH, str(HERE / "edge-mesh"), "party", *args], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        stdin = (self.tmp / "stdin").read_text() if (self.tmp / "stdin").exists() else ""
        return r.returncode, r.stdout, stdin

    def test_the_house_needs_a_nickname_and_records_it(self):
        code, out, cm = self.party("accept", "house", "--nick", "doomguy")
        self.assertEqual(code, 0, out)
        self.assertIn('data: {peer: "house", ports: "", nick: "doomguy"}', cm)
        self.assertIn("as doomguy: your nickname and a view through your eyes are shown there, never your player name", out)

    def test_no_nickname_or_a_bad_one_records_nothing(self):
        for args in ((), ("--nick", "alice"), ("--nick", "robot-a"), ("--nick", "watch-me"), ("--nick", "host"),
                     ("--nick", "Doom Guy"), ("--nick", "x"), ("--nick", "a" * 16), ("--nick", "a;id"), ("--nick", "good\nnick: x"), ("--nick",)):
            with self.subTest(args=args):
                code, out, cm = self.party("accept", "house", *args)
                self.assertEqual((code, cm), (2, ""), out)
                self.assertTrue("not your player name" in out or "needs a value" in out, out)

    def test_a_nickname_is_for_the_house_only_and_other_parties_are_unchanged(self):
        self.assertEqual(self.party("accept", "bob", "--nick", "doomguy")[0], 2)
        code, out, cm = self.party("accept", "bob", "--ports", "10666/UDP")
        self.assertEqual(code, 0, out)
        self.assertIn('data: {peer: "bob", ports: "10666/UDP"}', cm)
        self.assertNotIn("BROADCAST", out)

    def test_list_leave_and_usage_still_work_in_every_posix_shell(self):
        """PR #146 review: under dash a `shift` past the arguments ended the script, silently, for `party list` and `party leave`."""
        for sh in sorted({SH, *(x for x in (shutil.which("dash", path="/usr/bin:/bin"), shutil.which("bash", path="/usr/bin:/bin")) if x)}):
            with self.subTest(sh=sh):
                code, out, _ = self.party("list", sh=sh)
                self.assertEqual(code, 0, out)
                self.assertIn("NICK:.data.nick", (self.tmp / "calls").read_text())
                self.assertEqual(self.party("leave", sh=sh)[:2], (0, "left: the host closes the party at its next tick\n"))
                self.assertEqual(self.party("leave", "bob", sh=sh)[0], 0)
                code, out, _ = self.party(sh=sh)
                self.assertEqual(code, 2)
                self.assertIn("usage:", out)
                code, out, _ = self.party("accept", "house", "--nick", "doomguy", sh=sh)
                self.assertEqual(code, 0, out)

    def test_without_its_player_name_the_cli_refuses_the_nickname(self):
        self.kc.write_text("apiVersion: v1\nkind: Config\n")
        code, out, cm = self.party("accept", "house", "--nick", "doomguy")
        self.assertEqual((code, cm), (2, ""))
        self.assertIn("your player name is not in the kubeconfig", out)


@unittest.skipUnless(SH and os.name == "posix", "needs sh on Linux or macOS")
class AgentTest(unittest.TestCase):
    """#211: `edge-mesh agent` makes a pod in the player's own namespace, and reaches it with their own credential."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        b = self.tmp / "bin"
        b.mkdir()
        (b / "ip").write_text('#!/bin/sh\necho "    inet 10.77.0.5/24 scope global nebula1"\n')
        (b / "kubectl").write_text(f'#!/bin/sh\necho "$KUBECONFIG $*" >>{self.tmp}/calls\ncase "$*" in "get pods -o name") echo "$STUB_PODS" ;; "get configmap party-house"*) printf %s "$STUB_NICK" ;;\n'
                                   f'  "apply -f -") cat >{self.tmp}/pod ;; esac\n')
        (b / "sleep").write_text("#!/bin/sh\n")
        for f in b.iterdir():
            f.chmod(0o755)
        self.kc = self.tmp / "kubeconfig"
        self.kc.write_text(KUBECONFIG)

    def agent(self, *args, **env):
        env = {"PATH": f"{self.tmp / 'bin'}:/usr/bin:/bin", "KUBECONFIG": str(self.kc), **env}
        r = subprocess.run([SH, str(HERE / "edge-mesh"), "agent", *args], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        pod = (self.tmp / "pod").read_text() if (self.tmp / "pod").exists() else ""
        return r.returncode, r.stdout + r.stderr, pod

    IMG = ("--image", "localhost/emesh-doom:12.3.0-abc")

    def test_it_joins_a_friends_game_ones_own_and_the_house_by_nickname(self):
        code, out, pod = self.agent("start", "bob", *self.IMG)
        self.assertEqual(code, 0, out)
        self.assertIn("client.sh doom.play-bob.svc.cluster.local 10666 3600 alice;", pod)
        self.assertIn("SEAT=1", pod)
        self.assertIn("automountServiceAccountToken: false", pod)
        self.assertRegex(out, r"claude mcp add doom -- /.*/edge-mesh agent mcp")
        self.assertIn("client.sh doom 10666 3600 alice;", self.agent("start", "alice", *self.IMG)[2])
        self.assertEqual(self.agent("start", "bob", *self.IMG, STUB_PODS="pod/doom-agent-of-mine\npod/my-doom-play-bob")[0], 0, "other pods are no player of theirs")
        pod = self.agent("start", "house", *self.IMG, STUB_NICK="eagle-eye")[2]
        self.assertIn("client.sh doom.house.svc.cluster.local 10666 3600 eagle-eye;", pod)
        self.assertNotIn("alice", pod, "the house is broadcast: never the player's name")

    def test_what_it_refuses_makes_no_pod(self):
        for args, env, why in ((("start", "bob"), {}, "usage"), (("start", "bob;id", *self.IMG), {}, "usage"), (("start", "bob\nx", *self.IMG), {}, "usage"),
                               (("start", "bob", "--image", "docker.io/x:1"), {}, "the image"), (("start", "bob", "--image", self.IMG[1] + "\nx: y"), {}, "the image"),
                               (("start", "house", *self.IMG), {}, "party accept house"), (("start", "bob", *self.IMG), {"STUB_PODS": "pod/doom-agent"}, "there already"),
                               (("start", "bob", *self.IMG), {"STUB_PODS": "pod/doom-play-bob"}, "from your browser"), (("dance",), {}, "usage"), ((), {}, "usage")):
            with self.subTest(args=args):
                code, out, pod = self.agent(*args, **env)
                self.assertEqual((code, pod), (2, ""), out)
                self.assertIn(why, out)

    def test_mcp_reaches_only_its_own_pod_with_the_accounts_own_credential(self):
        home = self.tmp / "home"
        (home / ".config" / "edge-mesh").mkdir(parents=True)
        mine = home / ".config" / "edge-mesh" / "kubeconfig"
        mine.write_text(KUBECONFIG)
        ask = '{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "look"}}\n'
        r = subprocess.run([SH, str(HERE / "edge-mesh"), "agent", "mcp", "--pictures", str(self.tmp / "pictures")], input=ask, capture_output=True, text=True,
                           env={"PATH": f"{self.tmp / 'bin'}:/usr/bin:/bin", "HOME": str(home)})
        self.assertIn('"id": 1', r.stdout, r.stderr)
        if not os.access("/etc/edge-mesh/kubeconfig", os.R_OK):
            self.assertEqual((self.tmp / "calls").read_text(), f"{mine} exec -i doom-agent -- sh -c cat /tmp/seat.json\n")


if __name__ == "__main__":
    unittest.main()
