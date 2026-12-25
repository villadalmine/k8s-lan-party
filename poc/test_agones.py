"""The house's match under Agones (#207, docs/AGONES.md): the hook that says who plays and whether the server answers, the Fleet, its network
rule, and what `mesh host house engine|start|stop|down` do. No cluster: incus, and the kubectl and helm behind it, are a stub that logs."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "doom"))
import agones  # noqa: E402
import match_hook as hook  # noqa: E402
import watcher  # noqa: E402

IMG = "localhost/emesh-doom:1"


class Hook(unittest.TestCase):
    def play(self, *lines):
        s = set()
        for x in lines:
            hook.follow(s, "[20:00:01] " + x + "\n")
        return hook.people(s)

    def test_a_person_counts_from_joining_to_leaving_whatever_the_way_out(self):
        self.assertEqual(self.play("eagle has connected."), set(), "connected is not playing: a view connects too")
        self.assertEqual(self.play("eagle joined the game."), {"eagle"})
        self.assertEqual(self.play("eagle eye joined the game on the BLUE team."), {"eagle eye"})
        for out in ("disconnected. (3 FRAGS, 1 DEATHS)", "timed out. (0 FRAGS, 0 DEATHS)", "was kicked from the server!",
                    "was kicked from the server! (Reason: x)", "became a spectator. (0 FRAGS, 0 DEATHS)"):
            self.assertEqual(self.play("eagle joined the game.", "eagle " + out), set(), out)

    def test_robots_are_not_people_and_a_new_name_is_followed(self):
        self.assertEqual(self.play("robot-a joined the game.", "robot-b joined the game on the RED team."), set())
        self.assertEqual(self.play("eagle joined the game.", "eagle changed his name to owl.", "eagle disconnected. (0 FRAGS, 0 DEATHS)"), {"owl"})

    def test_what_somebody_types_changes_nothing(self):
        self.assertEqual(self.play("eagle joined the game.", "<CHAT> owl: eagle disconnected. (0 FRAGS)", "<CHAT> owl: fox joined the game."), {"eagle"})

    def test_a_line_still_being_written_waits_for_its_end(self):
        import io
        log, s = io.StringIO(), set()

        def says(text, rest):
            at = log.tell()
            log.write(text)
            log.seek(at)
            lines, rest = hook.whole_lines(log, rest)
            for x in lines:
                hook.follow(s, x)
            return rest
        rest = says("[20:00:01] robot-a joined the game.\n[20:00:02] eagle joi", "")
        self.assertEqual((s, rest), ({"robot-a"}, "[20:00:02] eagle joi"))
        self.assertEqual((says("ned the game.\n", rest), s), ("", {"robot-a", "eagle"}))

    def test_it_asks_the_game_itself(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

            def one():
                data, who = s.recvfrom(64)
                s.sendto(data + b"the server", who)
            threading.Thread(target=one, daemon=True).start()
            self.assertTrue(hook.answers(port=port))
            self.assertFalse(hook.answers(port=port), "a socket that is open and says nothing is a hung server")

    def test_the_local_api_is_asked_with_an_empty_json(self):
        got = []

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                got.append((self.path, self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *a):
                pass
        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        old = os.environ.get("AGONES_SDK_HTTP_PORT")
        os.environ["AGONES_SDK_HTTP_PORT"] = str(srv.server_port)
        try:
            self.assertTrue(hook.sdk("/allocate"))
            os.environ["AGONES_SDK_HTTP_PORT"] = "1"
            self.assertFalse(hook.sdk("/health"), "Agones's side not there yet: said again at the next pass")
        finally:
            os.environ.pop("AGONES_SDK_HTTP_PORT") if old is None else os.environ.update(AGONES_SDK_HTTP_PORT=old)
        self.assertEqual(got, [("/allocate", b"{}")])


class Fleet(unittest.TestCase):
    def test_no_port_on_the_machine_no_token_and_nothing_privileged(self):
        f = agones.fleet(IMG)
        gs = f["spec"]["template"]["spec"]
        self.assertEqual([p["portPolicy"] for p in gs["ports"]], ["None"])
        self.assertNotIn("hostPort", json.dumps(f))
        pod = gs["template"]["spec"]
        self.assertTrue(pod["securityContext"]["runAsNonRoot"])
        for c in pod["containers"]:
            self.assertEqual((c["securityContext"], c["imagePullPolicy"]), (agones.LOCKED, "Never"), c["name"])
        hookc = next(c for c in pod["containers"] if c["name"] == "hook")
        self.assertIn({"name": "no-token", "mountPath": agones.TOKEN_PATH, "readOnly": True}, hookc["volumeMounts"])
        compile(hookc["command"][2], "hook", "exec")

    def test_the_server_is_the_plain_pods(self):
        for mode in ("dm", "team"):
            y = subprocess.run([str(HERE / "doom" / "pod.sh"), "server", IMG, mode], capture_output=True, text=True, check=True).stdout
            c = agones.fleet(IMG, mode)["spec"]["template"]["spec"]["template"]["spec"]["containers"][0]
            r = c["resources"]
            self.assertIn("command: [%s]" % ", ".join(x if " " not in x else f'"{x}"' for x in c["command"]), y)
            self.assertIn("requests: {cpu: %(cpu)s, memory: %(memory)s}" % r["requests"], y)
            self.assertIn("limits: {cpu: %s, memory: %s, ephemeral-storage: %s}" % (r["limits"]["cpu"], r["limits"]["memory"], r["limits"]["ephemeral-storage"]), y)

    def test_the_rule_opens_the_api_server_only(self):
        c = agones.net("cilium", "10.77.0.2")["spec"]
        self.assertEqual(c["egress"], [{"toEntities": ["kube-apiserver"], "toPorts": [{"ports": [{"port": "6443", "protocol": "TCP"}]}]}])
        f = agones.net("flannel", "10.77.0.2")["spec"]
        self.assertEqual((f["policyTypes"], f["egress"]), (["Egress"], [{"to": [{"ipBlock": {"cidr": "10.77.0.2/32"}}], "ports": [{"port": 6443, "protocol": "TCP"}]}]))
        self.assertEqual(c["endpointSelector"], f["podSelector"])

    def test_the_house_has_room_for_two_matches_while_one_takes_over(self):
        def hard(**kw):
            return next(o for o in watcher.manifests({**watcher.load_config(HERE / "pool.yaml")}, house=True, **kw)["items"] if o["kind"] == "ResourceQuota")["spec"]["hard"]
        self.assertEqual((hard()["limits.cpu"], hard(agones=True)["limits.cpu"]), ("3000m", "3600m"))
        self.assertEqual((hard()["limits.memory"], hard(agones=True)["limits.memory"], hard(agones=True)["pods"]), ("2560Mi", "3072Mi", "11"))

    def test_the_match_moved_on_only_when_no_older_one_is_played(self):
        def gs(state, image):
            return {"status": {"state": state}, "spec": {"template": {"spec": {"containers": [{"image": image}]}}}}
        self.assertEqual(agones.runs({"items": [gs("Ready", "b"), gs("Shutdown", "a")]}), "b")
        self.assertEqual(agones.runs({"items": [gs("Ready", "b"), gs("Allocated", "a")]}), "")
        self.assertEqual(agones.runs({"items": [gs("Scheduled", "b")]}), "")

    def test_the_state_is_said_in_words_and_an_absent_image_is_named(self):
        self.assertEqual(agones.state({"items": [{"metadata": {"name": "doom-x"}, "status": {"state": "Allocated"}}, {"metadata": {"name": "doom-y"}}]}),
                         ["doom-x Allocated: somebody plays: a new version waits until they leave", "doom-y Creating: starting"])
        n = {"metadata": {"name": "pc", "labels": {watcher.TRUST: "own"}}, "status": {"conditions": [{"type": "Ready", "status": "True"}], "images": [{"names": [IMG]}]}}
        self.assertEqual((agones.lacks({"items": [n]}, IMG), agones.lacks({"items": [n]}, IMG + "2")), ([], ["pc"]))


STUB = r"""#!/bin/bash
# incus: `exec emesh-cp -- k3s kubectl ...` and `... helm ...`; what a kubectl get prints comes from files of $FAKE
[ "$1 $2 $3" = "exec emesh-cp --" ] || exit 0
shift 3; args="$*"; echo "$args" >>"$FAKE/log"
case "$args" in
  *" apply --dry-run"*) cat >/dev/null ;;
  *" apply "*) cat >>"$FAKE/applied"; echo >>"$FAKE/applied" ;;
  *"get namespace house"*) [ -e "$FAKE/nohouse" ] || echo namespace/house ;;
  *"get customresourcedefinitions"*) [ ! -e "$FAKE/silent" ] || exit 1; cat "$FAKE/crd" 2>/dev/null ;;
  *"get fleets.agones.dev doom"*image}*) cat "$FAKE/fimg" 2>/dev/null ;;
  *"get fleets.agones.dev doom"*command}*) [ ! -s "$FAKE/fimg" ] || printf '["server.sh"]' ;;
  *"get gameservers.agones.dev,fleets.agones.dev"*) [ ! -s "$FAKE/fimg" ] || echo fleet.agones.dev/doom ;;
  *"get gameservers.agones.dev"*) echo '{"items": [{"metadata": {"name": "doom-x"}, "status": {"state": "Ready"}, "spec": {"template": {"spec": {"containers": [{"image": "'"$(cat "$FAKE/runs" 2>/dev/null)"'"}]}}}}]}' ;;
  *"get pods -n house"*items*) cat "$FAKE/pods" 2>/dev/null ;;
  *"get pod doom-server"*"-o name"*) [ ! -e "$FAKE/plain" ] || echo pod/doom-server ;;
  *"get pod doom-server"*command*) [ ! -e "$FAKE/plain" ] || printf '["server.sh"]' ;;
  *"get nodes -o json"*) cat "$FAKE/nodes" ;;
  *"get service doom"*) ;;
  *"get pod "*"-o name"*) echo pod/there ;;
  *helm*uninstall*) rm -f "$FAKE/crd" ;;
  *helm*install*) [ ! -e "$FAKE/helmfails" ] || exit 1; echo crd >"$FAKE/crd" ;;
  *"-o json"*) echo '{"items": []}' ;;
esac
exit 0
"""


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class Mesh(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp(prefix="ag"))
        self.addCleanup(shutil.rmtree, self.t, True)
        (self.t / "bin").mkdir()
        (self.t / "fake").mkdir()
        (self.t / "state").mkdir()
        (self.t / "state" / "game.env").write_text("GAME_RUNTIME=incus\nGAME_CNI=cilium\nGAME_TAINT=no\n")
        stub = self.t / "bin" / "incus"
        stub.write_text(STUB)
        stub.chmod(0o755)
        self.nodes(["other"])
        self.engine = self.t / "state" / "house" / "engine"
        self.img = subprocess.run([str(HERE / "doom" / "build.sh"), "--name"], capture_output=True, text=True, check=True).stdout.strip()

    def nodes(self, images):
        (self.t / "fake" / "nodes").write_text(json.dumps({"items": [{"metadata": {"name": "pc", "labels": {watcher.TRUST: "own"}}, "status": {
            "conditions": [{"type": "Ready", "status": "True"}], "allocatable": {"cpu": "8", "memory": "16Gi"}, "images": [{"names": images}]}}]}))

    def put(self, name, text="1"):
        (self.t / "fake" / name).write_text(text)

    def mesh(self, *a):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("EMESH_", "GAME_", "INCUS_")) and k not in ("RUNTIME", "CNI", "TAINT")}
        env.update(PATH=f"{self.t}/bin:{os.environ['PATH']}", FAKE=str(self.t / "fake"), EMESH_STATE=str(self.t / "state"), EMESH_CACHE=str(self.t / "cache"), EMESH_DIRECT="1")
        r = subprocess.run([str(HERE / "mesh"), "host", "house", *a], env=env, capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout + r.stderr

    def log(self):
        p = self.t / "fake" / "log"
        return p.read_text() if p.exists() else ""

    def applied(self):
        p = self.t / "fake" / "applied"
        return p.read_text() if p.exists() else ""

    def test_off_by_default_and_the_permissions_are_accepted_by_hand(self):
        self.assertEqual(self.mesh("engine"), (0, "house: pod\n"))
        rc, out = self.mesh("engine", "agones")
        self.assertEqual(rc, 2)
        self.assertIn("read every Secret of this cluster", out)
        self.assertFalse(self.engine.exists())
        self.assertNotIn("helm", self.log())

    def test_chosen_it_installs_on_the_hosts_machine_and_opens_the_api(self):
        rc, out = self.mesh("engine", "agones", "--accept-cluster-wide")
        self.assertEqual(rc, 0, out)
        helm = next(x for x in self.log().splitlines() if "helm upgrade" in x)
        for p in ("controller", "extensions"):
            self.assertIn(f"agones.{p}.nodeSelector.node-restriction\\.kubernetes\\.io/trust=own", helm)
        self.assertIn("agones.ping.install=false", helm)
        self.assertIn("agones.allocator.install=false", helm)
        self.assertIn("agones.registerApiService=false", helm, "an API served by one machine would keep every namespace from being deleted while it is off")
        self.assertIn('"CiliumNetworkPolicy"', self.applied())
        self.assertEqual(self.mesh("engine"), (0, "house: agones\n"))

    def test_an_install_that_fails_can_be_taken_back(self):
        self.put("helmfails")
        rc, out = self.mesh("engine", "agones", "--accept-cluster-wide")
        self.assertEqual(rc, 4)
        self.assertIn("mesh host house engine pod", out)
        self.assertEqual(self.mesh("start")[0], 3, "no match without it")
        rc, out = self.mesh("engine", "pod")
        self.assertEqual((rc, self.engine.exists()), (0, False), out)
        self.assertIn("helm uninstall agones", self.log())

    def test_a_match_that_runs_is_stopped_first(self):
        self.put("plain")
        rc, out = self.mesh("engine", "agones", "--accept-cluster-wide")
        self.assertEqual(rc, 3)
        self.assertIn("mesh host house stop", out)
        (self.t / "fake" / "plain").unlink()
        self.assertEqual(self.mesh("engine", "agones", "--accept-cluster-wide")[0], 0)
        self.put("fimg", self.img)
        self.assertEqual(self.mesh("engine", "pod")[0], 3, "its controller is what ends the match")
        self.assertNotIn("helm uninstall", self.log())

    def start(self):
        self.assertEqual(self.mesh("engine", "agones", "--accept-cluster-wide")[0], 0)
        return self.mesh("start")

    def test_start_makes_a_fleet_and_its_service_and_no_plain_server(self):
        rc, out = self.start()
        self.assertEqual(rc, 0, out)
        self.assertIn('"kind": "Fleet"', self.applied())
        self.assertIn("kind: Service", self.applied())
        self.assertNotIn("name: doom-server,", self.applied())
        self.assertIn("match doom-x Ready: nobody plays but the robots", self.mesh("status")[1])

    def test_a_new_version_goes_out_only_when_the_machine_has_its_image(self):
        self.put("fimg", "localhost/emesh-doom:old")
        rc, out = self.start()
        self.assertEqual(rc, 0, out)
        self.assertIn(f"the match stays on localhost/emesh-doom:old: {self.img} is not on pc", out)
        self.assertNotIn('"kind": "Fleet"', self.applied())
        self.nodes([self.img])
        rc, out = self.mesh("start")
        self.assertIn(f"the match goes to {self.img} when nobody plays", out)
        self.assertIn('"kind": "Fleet"', self.applied())

    def test_the_robots_and_views_follow_the_match_and_never_go_before_it(self):
        self.put("fimg", self.img)
        self.put("pods", f"doom-bot-a localhost/emesh-doom:old\ndoom-bot-b {self.img}\ndoom-x localhost/emesh-doom:old\ndoom-watch-house-b localhost/emesh-doom:old\n")
        self.put("runs", "localhost/emesh-doom:old")
        rc, out = self.start()
        self.assertEqual(rc, 0, out)
        self.assertIn("follow when the match is on", out)
        self.assertNotIn("mesh host house stop && ", out, "nobody is told to cut off who plays")
        self.assertNotIn("delete pod doom-bot-a", self.log())
        self.put("runs", self.img)
        with mock.patch.dict(os.environ, HOUSE_BRAIN_A="no-such-brain"):   # it could not be made again: it stays
            rc, out = self.mesh("start")
        self.assertNotEqual(rc, 0, "said, not hidden")
        self.assertIn("delete pod doom-watch-house-b -n house", self.log(), out)
        self.assertNotIn("delete pod doom-bot-a", self.log())
        rc, out = self.mesh("start")
        self.assertIn("delete pod doom-bot-a doom-watch-house-b -n house", self.log(), out)

    def test_it_is_taken_back_even_when_the_house_is_gone(self):
        self.assertEqual(self.mesh("engine", "agones", "--accept-cluster-wide")[0], 0)
        self.put("nohouse")
        self.assertEqual(self.mesh("down")[0], 0)
        self.assertIn("helm uninstall agones", self.log())

    def test_a_cluster_that_does_not_answer_stops_every_change(self):
        self.start()
        self.put("silent")
        before = self.log()
        for verb in (("stop",), ("engine", "pod"), ("start",), ("down",)):
            rc, out = self.mesh(*verb)
            self.assertNotEqual(rc, 0, verb)
            self.assertIn("does not answer", out, verb)
        new = self.log()[len(before):]
        self.assertNotIn("delete", new)
        self.assertNotIn("helm", new)
        self.assertTrue(self.engine.exists())

    def test_stop_and_down_end_the_match_while_its_controller_is_there(self):
        self.start()
        self.assertEqual(self.mesh("stop")[0], 0)
        self.assertIn("delete fleets.agones.dev doom -n house", self.log())
        rc, out = self.mesh("down")
        self.assertEqual(rc, 0, out)
        log = self.log()
        self.assertLess(log.rindex("delete gameservers.agones.dev"), log.index("helm uninstall"))
        self.assertLess(log.index("helm uninstall"), log.index("delete namespace house"))
        self.assertFalse(self.engine.exists())


if __name__ == "__main__":
    unittest.main()
