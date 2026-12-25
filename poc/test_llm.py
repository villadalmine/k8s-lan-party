"""The house's language models behind one gateway (#42, #137, docs/AI-GATEWAY.md): what the host may write down, the budgets, the objects and who
reaches what. No cluster: kubectl is a function that remembers. The real gateway is tried by poc-llm; AGENTGATEWAY_CHECK=1 has it read our file here."""
from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import llm  # noqa: E402
import watcher  # noqa: E402

SECRET = "sk-the-real-key-of-the-host"
STATUS = {"budgets": [{"apiKeyName": "robot-b", "name": "day_usd", "limit": {"unit": "USD", "amount": "0.25"}, "usage": {"used": "0.3", "remaining": "0", "exceeded": True}}]}


class Kubectl:
    """Every call, what went on stdin, and what each namespace has."""

    def __init__(self, namespaces=("house", "play-romero")):
        self.calls, self.applied, self.namespaces, self.fail = [], [], set(namespaces), ""

    def __call__(self, argv, input="", **kw):
        a = argv[1:]
        self.calls.append(a)
        out = ""
        if self.fail and self.fail in " ".join(a):
            return subprocess.CompletedProcess(argv, 1, "", "error: refused " + input)
        if a[0] == "apply" and input.startswith("{"):
            self.applied.append(json.loads(input))
            self.namespaces |= {o["metadata"]["name"] for o in self.applied[-1]["items"] if o["kind"] == "Namespace"}
        elif a[:2] == ["get", "namespace"]:
            out = f"namespace/{a[2]}" if a[2] in self.namespaces else ""
        elif a[:3] == ["get", "deploy", "gateway"]:
            out = "1"
        elif a[:2] == ["delete", "namespace"]:
            self.namespaces.discard(a[2])
        elif a[0] == "exec" and "budgets" in a[-1]:
            out = json.dumps(STATUS)
        return subprocess.CompletedProcess(argv, 0, out, "")


class Case(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.state, self.k = Path(self.d.name), Kubectl()
        self.key = self.state / "real.key"
        self.key.write_text(SECRET + "\n")
        self.key.chmod(0o600)
        look = {"model.lan": "192.168.1.5", "openrouter.ai": "104.18.2.115", "api.example.com": "93.184.216.34", "127.0.0.1": "127.0.0.1", "10.78.0.2": "10.78.0.2"}

        def names(host, *_):
            if host not in look:
                raise OSError("unknown")
            return [(2, 1, 6, "", (look[host], 0))]
        p = mock.patch.object(llm.socket, "getaddrinfo", names)
        p.start()
        self.addCleanup(p.stop)

    def do(self, *argv, code=0, cni="flannel"):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(llm, "Cluster", lambda kc: self.cluster()), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = llm.main([*argv, "--state", str(self.state), "--image", "gw:1", "--meter", "busybox:1", "--cni", cni])
        self.assertEqual(got, code, out.getvalue() + err.getvalue())
        self.assertNotIn(SECRET, out.getvalue() + err.getvalue())
        return out.getvalue() + err.getvalue()

    def cluster(self):
        c = llm_cluster("kc")
        c.run = self.k
        return c

    def ready(self, cni="flannel"):
        self.do("provider", "lab", "--url", "http://model.lan:8000/v1")
        self.do("model", "plan", "lab", "small", "--free")
        self.do("on", cni=cni)

    def last(self, kind, name=None):
        return next(o for ap in reversed(self.k.applied) for o in ap["items"] if o["kind"] == kind and name in (None, o["metadata"]["name"]))

    def files(self):
        return {k: base64.b64decode(v).decode() for k, v in self.last("Secret", "config")["data"].items()}


llm_cluster = llm.Cluster


class TestFile(unittest.TestCase):
    def bad(self, old, new, why):
        text = (HERE / "llm.yaml").read_text()
        self.assertIn(old, text)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "llm.yaml"
            p.write_text(text.replace(old, new, 1))
            with self.assertRaisesRegex((llm.LlmError, llm.brains.BrainsError), why):
                llm.load(p)

    def test_ours_is_valid_and_names_no_address_and_no_key(self):
        text = (HERE / "llm.yaml").read_text()
        self.assertEqual(set(llm.load(HERE / "llm.yaml")["names"]), {"plan", "talk", "see"})
        self.assertNotRegex(text, r"https?://|sk-|\d+\.\d+\.\d+\.\d+")

    def test_what_it_refuses(self):
        self.bad("answer: 120", "answer: 0", "1 to 4000")
        self.bad("answer: 120", "tokens: 120", "what and answer")
        self.bad("hour_tokens: 250000", 'hour_tokens: "many"', "whole number")
        self.bad('day_usd: "0.25"', 'day_usd: "-1"', "0 to 1000")
        self.bad('day_usd: "0.25"', 'day_usd: "NaN"', "0 to 1000")
        self.bad("asks_a_minute: 30", "asks_a_minute: 0", "asks_a_minute goes")
        self.bad("house:", "home:", "llm.yaml has")


class TestChoice(Case):
    def test_a_model_without_a_price_is_refused(self):
        """agentgateway 1.8.1 charges nothing, and stops nobody, for a model it has no price of: seen on 2026-12-25."""
        self.do("provider", "lab", "--url", "http://model.lan:8000/v1")
        self.assertIn("what it costs", self.do("model", "plan", "lab", "small", code=2))
        self.assertIn("what it costs", self.do("model", "plan", "lab", "small", "--free", "--price", "1,2", code=2))
        for p in ("1", "1,2,3", "-1,2", "x,2", "inf,2"):
            self.do("model", "plan", "lab", "small", f"--price={p}", code=2)
        self.do("model", "plan", "lab", "small", "--price", "0.13,0.59")

    def test_addresses_and_key_files(self):
        for u in ("model.lan:8000", "ftp://model.lan", "http://u:p@model.lan", "http://model.lan/v1?key=x", "http://model.lan:0/v1", "http://model.lan:99999/v1"):
            self.do("provider", "lab", "--url", u, code=2)
        self.assertIn("read on the way", self.do("provider", "far", "--url", "http://api.example.com/v1", "--key-file", str(self.key), code=2))
        self.key.chmod(0o644)
        self.assertIn("others can read", self.do("provider", "far", "--url", "https://api.example.com/v1", "--key-file", str(self.key), code=2))
        self.key.chmod(0o600)
        self.do("provider", "far", "--url", "https://api.example.com/v1", "--key-file", str(self.key))
        f = self.state / "llm" / "llm.json"
        self.assertEqual(f.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(SECRET, f.read_text())
        self.do("model", "plan", "far", "m", "--free", "--extra", '{"max_tokens": 9}', code=2)
        self.do("model", "nothing", "far", "m", "--free", code=2)
        self.do("model", "plan", "nobody", "m", "--free", code=2)

    def test_the_keys_never_add_up_to_more_than_the_house_gives(self):
        self.ready()
        for c in ("robot-a", "robot-b", "host"):
            self.do("key", c)
        self.assertIn("add up to 1.25", self.do("key", "romero", "--day-usd", "0.50", code=2))
        self.assertNotIn("romero", llm.read(self.state)["keys"])
        self.do("key", "romero", "--day-usd", "0.25")
        self.do("key", "romero", "--day-usd", "0.10")   # again: another key, and its own budget is not counted twice
        self.do("key", "romero", "--day-usd", "0", code=2)
        self.do("key", "petersen", code=2)              # no namespace here
        self.do("key", "romero", "--names", "plan,nothing", code=2)


class TestGateway(Case):
    def test_off_until_asked_and_nothing_is_made_before(self):
        self.do("provider", "lab", "--url", "http://model.lan:8000/v1")
        self.assertEqual(self.k.applied, [])
        self.assertIn("no name has a model", self.do("on", code=2))
        self.assertIn("llm: o", self.do("status"))

    def test_the_config_holds_every_limit(self):
        self.ready()
        self.do("key", "robot-b", "--names", "plan")
        c = json.loads(self.files()["config.yaml"])
        key = c["llm"]["policies"]["apiKey"]["keys"][0]
        self.assertEqual(c["llm"]["policies"]["apiKey"]["mode"], "strict")
        self.assertEqual((key["metadata"]["name"], key["allowedModels"]), ("robot-b", ["plan"]))
        self.assertEqual({(b["name"], b["limit"]["unit"], b["limit"]["amount"], b["window"]["rolling"], b["onBudgetExceeded"]) for b in key["budgets"]},
                         {("hour_tokens", "Tokens", 250000, "1h", "Block"), ("day_tokens", "Tokens", 3000000, "24h", "Block"), ("day_usd", "USD", 0.25, "24h", "Block")})
        self.assertEqual(c["llm"]["policies"]["localRateLimit"][0]["key"], "apiKey.name")
        self.assertEqual(c["llm"]["models"][0]["overrides"]["max_tokens"], 120)
        self.assertEqual(c["frontendPolicies"]["http"]["maxBufferSize"], 256 * 1024)
        self.assertEqual(c["config"]["adminAddr"], "127.0.0.1:15000")
        self.assertEqual(json.loads(self.files()["prices.json"])["providers"]["openai"]["models"]["small"]["rates"], {"input": "0", "output": "0"})

    def test_a_client_key_is_made_here_and_kept_only_as_its_hash(self):
        self.ready()
        out = self.do("key", "romero")
        s = self.last("Secret", "llm-romero")
        key = base64.b64decode(s["data"]["key"]).decode()
        self.assertEqual(s["metadata"]["namespace"], "play-romero")
        self.assertNotIn(key, out + (self.state / "llm" / "llm.json").read_text() + json.dumps(self.files()))
        self.assertIn("sha256:" + hashlib.sha256(key.encode()).hexdigest(), self.files()["config.yaml"])
        kinds = [{o["metadata"]["name"] for o in ap["items"]} for ap in self.k.applied]
        self.assertGreater(kinds.index({"llm-romero", "llm-gateway"}), 0, "the gateway knows the key before the client has it")

    def test_the_real_key_is_in_the_gateways_secret_only(self):
        self.do("provider", "far", "--url", "https://openrouter.ai/api/v1", "--key-file", str(self.key))
        self.do("model", "plan", "far", "deepseek/deepseek-v4.1-flash", "--price", "0.13,0.59", "--extra", '{"reasoning": {"enabled": false}, "provider": {"sort": "latency"}}')
        self.do("on")
        self.do("key", "robot-a")
        self.assertEqual(self.files()["far.key"], SECRET)
        real = base64.b64encode(SECRET.encode()).decode()
        for ap in self.k.applied:
            for o in ap["items"]:
                if (o["kind"], o["metadata"]["name"]) != ("Secret", "config"):
                    self.assertNotIn(real, json.dumps(o))
                    self.assertNotIn(SECRET, json.dumps(o))
        self.assertFalse([c for c in self.k.calls if SECRET in " ".join(c)])
        m = json.loads(self.files()["config.yaml"])["llm"]["models"][0]
        self.assertEqual(m["overrides"]["provider"], {"sort": "latency", "max_price": {"prompt": 0.13, "completion": 0.59}}, "no server dearer than the price written down")
        self.assertEqual(m["params"]["apiKey"], {"file": "/config/far.key"})

    def test_an_error_of_the_cluster_does_not_repeat_what_it_was_given(self):
        self.do("provider", "far", "--url", "https://api.example.com/v1", "--key-file", str(self.key))
        self.do("model", "plan", "far", "m", "--price", "1,2")
        self.k.fail = "apply"
        self.do("on", code=2)   # do() looks for the key in what it printed

    def test_only_on_the_hosts_own_machine_and_locked_down(self):
        self.ready()
        self.assertEqual(self.last("Namespace")["metadata"]["labels"]["edge-mesh/watcher"], "host", "poc/watcher-policy.yaml holds its pods to an own machine")
        self.assertIn(["apply", "-f", "-"], self.k.calls)
        d = self.last("Deployment")["spec"]
        pod = d["template"]["spec"]
        self.assertEqual(pod["affinity"], {"nodeAffinity": watcher.affinity()})
        self.assertFalse(pod["automountServiceAccountToken"])
        self.assertTrue(pod["securityContext"]["runAsNonRoot"])
        self.assertEqual((d["replicas"], d["strategy"]["type"]), (1, "Recreate"))
        for c in pod["containers"]:
            self.assertTrue(c["securityContext"]["readOnlyRootFilesystem"])
            self.assertNotIn("hostPort", json.dumps(c))
        self.assertNotIn("type", self.last("Service", "llm")["spec"], "a ClusterIP: no port on the machine")

    def test_who_reaches_it_and_what_it_reaches(self):
        self.ready(cni="cilium")
        self.do("key", "robot-a", cni="cilium")
        self.do("key", "romero", cni="cilium")
        p = self.last("NetworkPolicy", "clients-in-models-out")["spec"]
        self.assertEqual([f["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"] for f in p["ingress"][0]["from"]], ["house", "play-romero"])
        self.assertTrue(all(f["podSelector"]["matchLabels"] == {"edge-mesh/llm": "yes"} for f in p["ingress"][0]["from"]))
        self.assertEqual(p["egress"][1:], [{"to": [{"ipBlock": {"cidr": "192.168.1.5/32"}}], "ports": [{"port": 8000, "protocol": "TCP"}]}])
        self.assertEqual(self.last("CiliumNetworkPolicy")["spec"]["egress"][0]["toEntities"], ["host"])
        self.do("provider", "far", "--url", "https://api.example.com/v1")
        self.do("model", "plan", "far", "m", "--price", "1,2", cni="cilium")
        far = self.last("NetworkPolicy", "clients-in-models-out")["spec"]["egress"][1]
        self.assertEqual((far["to"][0]["ipBlock"]["cidr"], far["ports"][0]["port"]), ("0.0.0.0/0", 443))
        self.assertIn("10.0.0.0/8", far["to"][0]["ipBlock"]["except"])
        self.assertEqual(self.last("CiliumNetworkPolicy")["spec"]["egress"], [{}])
        self.do("provider", "here", "--url", "http://127.0.0.1:8000/v1")
        self.assertIn("own pod", self.do("model", "plan", "here", "m", "--free", code=2))

    def test_switches(self):
        self.ready()
        was = self.last("Deployment")["spec"]["template"]["metadata"]["annotations"]
        self.do("off", "lab")
        self.assertEqual(json.loads(self.files()["config.yaml"])["llm"]["models"], [])
        self.assertNotEqual(self.last("Deployment")["spec"]["template"]["metadata"]["annotations"], was, "another config is another pod")
        self.do("off", "nobody", code=2)
        self.do("on", "lab")
        self.do("off")
        self.assertEqual(self.last("Deployment")["spec"]["replicas"], 0)
        self.assertIn("llm: off", self.do("status"))

    def test_a_refused_on_stays_off(self):
        self.do("provider", "lab", "--url", "http://model.lan:8000/v1")
        self.assertIn("no name has a model", self.do("on", code=2))
        self.do("model", "plan", "lab", "small", "--free")
        self.assertEqual(self.k.applied, [], "the next model does not start what was refused")

    def test_off_works_without_the_providers_key_or_its_name(self):
        self.do("provider", "lab", "--url", "http://model.lan:8000/v1", "--key-file", str(self.key))
        self.do("model", "plan", "lab", "small", "--price", "1,2")
        self.do("on")
        self.do("key", "robot-b")
        self.key.unlink()
        self.assertIn("real.key", self.do("unkey", "robot-b"))
        conf = json.loads(self.files()["config.yaml"])["llm"]
        self.assertEqual((conf["policies"]["apiKey"]["keys"], conf["models"]), ([], []), "the client is out, and what cannot answer is off")
        self.assertTrue(llm.read(self.state)["providers"]["lab"]["on"], "the host's own switch is as it was")
        self.do("off")
        items = {(o["kind"], o["metadata"]["name"]): o for o in self.k.applied[-1]["items"]}
        self.assertEqual(items["Deployment", "gateway"]["spec"]["replicas"], 0)
        self.assertEqual(sorted(items["Secret", "config"]["data"]), ["config.yaml", "prices.json"], "and the real key left the cluster")

    def test_each_of_two_broken_providers_can_be_switched_off_and_forgotten(self):
        self.do("provider", "lab", "--url", "http://model.lan:8000/v1", "--key-file", str(self.key))
        self.do("provider", "far", "--url", "https://api.example.com/v1", "--key-file", str(self.key))
        self.do("model", "plan", "lab", "small", "--free")
        self.do("model", "talk", "far", "big", "--price", "1,2")
        self.do("on")
        self.key.unlink()
        self.do("off", "lab")
        self.assertFalse(llm.read(self.state)["providers"]["lab"]["on"])
        self.do("forget", "far")
        self.assertEqual(sorted(llm.read(self.state)["providers"]), ["lab"])
        self.do("on", "lab", code=2)
        self.assertFalse(llm.read(self.state)["providers"]["lab"]["on"], "what cannot work is not switched on")

    def test_a_key_the_cluster_did_not_take_away_is_taken_away_the_next_time(self):
        self.ready()
        self.do("key", "romero")
        self.k.fail = "apply"
        self.do("drop-client", "romero", code=2)
        self.k.fail = ""
        self.assertIn("does not work any more", self.do("unkey", "romero"))
        self.assertEqual(json.loads(self.files()["config.yaml"])["llm"]["policies"]["apiKey"]["keys"], [])
        self.assertEqual(self.do("drop-client", "romero"), "", "done, and not again")

    def test_a_provider_written_down_again_keeps_its_switch(self):
        self.ready()
        self.do("off", "lab")
        self.do("provider", "lab", "--url", "http://model.lan:9000/v1")
        self.assertFalse(llm.read(self.state)["providers"]["lab"]["on"])

    def test_a_price_changes_for_every_name_of_that_model(self):
        self.do("provider", "lab", "--url", "http://model.lan:8000/v1")
        self.do("provider", "far", "--url", "https://api.example.com/v1")
        self.do("model", "plan", "lab", "small", "--price", "1,2")
        self.do("model", "talk", "lab", "small", "--price", "3,4")
        self.assertEqual({m["price"][0] for m in llm.read(self.state)["models"].values()}, {"3"})
        self.do("model", "see", "far", "small", "--price", "5,6", code=2)

    def test_an_extra_that_would_break_the_config_is_refused_and_not_kept(self):
        self.do("provider", "far", "--url", "https://openrouter.ai/api/v1")
        for extra in ('{"provider": "x"}', '{"provider": null}', '{"max_completion_tokens": 9000}', '{"n": 4}', "[]"):
            self.do("model", "plan", "far", "small", "--price", "1,2", "--extra", extra, code=2)
        self.assertEqual(llm.read(self.state)["models"], {})

    def test_a_key_taken_away_and_the_whole_thing_down(self):
        self.ready()
        for c in ("robot-a", "robot-b", "romero", "host"):
            self.do("key", c)
        self.do("unkey", "robot-a")
        self.assertIn(["delete", "secret", "llm-robot-a", "-n", "house", "--ignore-not-found"], self.k.calls)
        self.assertNotIn(["delete", "networkpolicy", "llm-gateway", "-n", "house", "--ignore-not-found"], self.k.calls, "robot-b still needs its way out")
        self.assertEqual(self.do("drop-client", "nobody"), "")   # what mesh host kick runs
        self.do("unkey", "nobody", code=2)
        self.do("down")
        self.assertIn(["delete", "networkpolicy", "llm-gateway", "-n", "house", "--ignore-not-found"], self.k.calls)
        self.assertFalse((self.state / "llm" / "host.key").exists())
        self.assertEqual((llm.read(self.state)["keys"], sorted(llm.read(self.state)["providers"])), ({}, ["lab"]))

    def test_status_says_what_was_spent_and_no_address_nor_key(self):
        self.ready()
        self.do("key", "robot-b")
        text, d = self.do("status"), json.loads(self.do("status", "--json"))
        self.assertIn("day_usd 0.3 of 0.25 STOPPED", text)
        self.assertEqual(d["keys"][0]["budgets"]["day_usd"], {"used": "0.3", "limit": "0.25", "over": True})
        self.assertEqual((d["on"], d["ready"], d["house"]), (True, True, {"day_usd": "1.00", "given": "0.25"}))
        self.assertNotRegex(text + json.dumps(d), r"model\.lan|https?://|[0-9a-f]{64}|vk-")
        self.assertEqual([n["answers"] for n in d["names"]], [True, False, False])

    @unittest.skipUnless(os.environ.get("AGENTGATEWAY_CHECK") and shutil.which("podman"), "AGENTGATEWAY_CHECK=1 and podman: the real gateway reads our file")
    def test_the_real_gateway_takes_our_file(self):
        self.do("provider", "far", "--url", "https://openrouter.ai/api/v1", "--key-file", str(self.key))
        self.do("model", "plan", "far", "m", "--price", "0.13,0.59")
        self.do("on")
        self.do("key", "robot-a")
        image = next(ln.split("=", 1)[1] for ln in (HERE / "stack.env").read_text().splitlines() if ln.startswith("AGENTGATEWAY_IMAGE="))
        d = self.state / "config"
        d.mkdir()
        for k, v in self.files().items():
            (d / k).write_text(v)
        r = subprocess.run(["podman", "run", "--rm", "--network", "none", "-v", f"{d}:/config:ro,z", image, "--validate-only", "-f", "/config/config.yaml"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
