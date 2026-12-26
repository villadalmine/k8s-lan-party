"""Player console scope and credential-handling checks from RFC PM01-PM05 (#100)."""
from __future__ import annotations

import base64
import contextlib
import http.client
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "console"))
sys.path.insert(0, str(HERE))
import player  # noqa: E402
import server  # noqa: E402


def jwt(exp=2000, sub="system:serviceaccount:play-alice:user"):
    enc = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
    return enc(b'{"alg":"none"}') + "." + enc(json.dumps({"exp": exp, "sub": sub}).encode()) + ".sig"


def kubeconfig(exp=2000, namespace="play-alice", name="alice", token=None, api="https://10.77.0.2:6443"):
    token = token or jwt(exp, f"system:serviceaccount:{namespace}:user")
    return (f"apiVersion: v1\nkind: Config\nclusters:\n- name: edge-mesh\n  cluster:\n    server: {api}\n"
            "users:\n- name: alice\n  user:\n    token: " + token + "\n"
            "contexts:\n- name: alice\n  context:\n    cluster: edge-mesh\n    user: alice\n    namespace: " + namespace + "\n"
            "current-context: " + name + "\n")


class FakeKubectl:
    def __init__(self):
        self.calls = []
        self.reply = {"items": []}
        self.replies = []
        self.returncode = 0
        self.stderr = ""

    def __call__(self, argv, *, input=None, capture_output=False, timeout=None, check=False):
        self.calls.append((argv, input))
        reply = self.replies.pop(0) if self.replies else self.reply
        return type("Result", (), {"returncode": self.returncode, "stdout": json.dumps(reply), "stderr": self.stderr})()


class PlayerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.cfg = self.home / "kubeconfig"
        self.cfg.write_text(kubeconfig())
        self.cfg.chmod(0o600)
        self.kc = FakeKubectl()
        self.now = [1600]
        self.p = player.Player(self.cfg, kubectl="kubectl", runner=self.kc, clock=lambda: self.now[0])
        state = self.home / ".config" / "edge-mesh"
        state.mkdir(parents=True, mode=0o700)
        os.chmod(state, 0o700)
        (state / "console").mkdir(mode=0o700)
        self.token = "p" * 40
        (state / "console" / "web.token.sha256").write_text(server.digest(self.token))
        self.p.state = state
        handler = type("TestPlayerHandler", (player.Handler,), {"player": self.p, "port": 0, "gate": server.Gate(), "static": {}})
        self.web = server.WebServer(("127.0.0.1", 0), handler)
        handler.port = self.web.server_address[1]
        thread = threading.Thread(target=self.web.serve_forever, daemon=True); thread.start()
        self.addCleanup(lambda: (self.web.shutdown(), self.web.server_close(), thread.join(timeout=2)))
        self.port = handler.port

    def request(self, path, method="GET", *, host=None, origin=None, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        h = {"Host": host or f"127.0.0.1:{self.port}", "Authorization": "Bearer " + self.token}
        if origin is not None: h["Origin"] = origin
        if body is not None: h["Content-Type"] = "application/json"
        c.request(method, path, body=None if body is None else json.dumps(body), headers=h)
        r = c.getresponse(); result = r.status, r.read(); c.close(); return result

    def test_pm01_loopback_only_address_validation(self):
        self.assertEqual(server.web_address("127.0.0.1:8091"), ("127.0.0.1", 8091))
        for bad in ("0.0.0.0:8091", "192.168.1.9:8091", "localhost:8091", "[::]:8091"):
            with self.subTest(bad=bad), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    server.web_address(bad)

    def test_pm02_countdown_and_node_connection_use_only_own_namespace(self):
        with patch("player.subprocess.run", return_value=type("R", (), {"returncode": 0, "stdout": '[{"operstate":"UP"}]'})()):
            got = self.p.get("status", {})
        self.assertEqual(got["seconds_left"], 400)
        self.assertEqual(got["node"]["nebula"], "up")
        self.assertIn("does not report Kubernetes Node Ready", got["node"]["note"])
        argv = self.kc.calls[-1][0]
        self.assertEqual(argv[3:7], ["get", "pods", "-n", "play-alice"])
        self.assertNotIn("nodes", argv)
        self.now[0] = 2100
        self.assertEqual(self.p.get("status", {})["seconds_left"], 0)
        self.kc.returncode, self.kc.stderr = 1, "Error from server (Unauthorized): token expired"
        expired = self.p.get("status", {})
        self.assertEqual(expired["node"]["api"], "expired or revoked")
        self.assertEqual(expired["seconds_left"], 0)

    def test_pm02_forbidden_read_is_named_as_outside_namespace(self):
        self.kc.returncode, self.kc.stderr = 1, 'Error from server (Forbidden): nodes is forbidden'
        with self.assertRaises(player.PlayerError) as e:
            self.p.get("status", {})
        self.assertEqual((e.exception.status, e.exception.code), (403, "outside-namespace"))

    def test_pm03_rejects_wrong_service_account_namespace_or_public_api_server(self):
        with tempfile.TemporaryDirectory() as t:
            cfg = Path(t) / "kubeconfig"
            cfg.write_text(kubeconfig(namespace="play-bob", name="bob", token=jwt()))
            with self.assertRaises(player.PlayerError):
                player.Player(cfg, kubectl="kubectl")
            cfg.write_text(kubeconfig(api="https://example.com:6443"))
            with self.assertRaises(player.PlayerError):
                player.Player(cfg, kubectl="kubectl")

    def test_events_parties_games_are_filtered_to_owned_namespace(self):
        self.kc.reply = {"items": [{"metadata": {"name": "party-bob", "annotations": {"edge-mesh/party-status": "active: ports 10666/UDP"}},
                                    "data": {"peer": "bob", "ports": "10666/UDP"}},
                                   {"metadata": {"name": "party-carol", "annotations": {"edge-mesh/party-status": "waiting for host reconciliation"}},
                                    "data": {"peer": "carol", "ports": ""}},
                                   {"metadata": {"name": "party-bad"}, "data": {"peer": "not valid"}}]}
        self.assertEqual(self.p.get("games", []), [{"peer": "bob", "ports": "10666/UDP", "status": "active: ports 10666/UDP",
                                                     "watching": False, "playing": False}])
        rows = self.p.get("parties", [])
        self.assertEqual([r["peer"] for r in rows], ["bob", "carol"])
        self.assertIn("-n", self.kc.calls[-1][0])
        self.assertIn("play-alice", self.kc.calls[-1][0])

    def test_a_watcher_stays_stoppable_when_the_host_closes_its_party(self):
        self.kc.replies = [
            {"items": []},
            {"items": [{"metadata": {"name": "doom-watch-bob"}, "status": {"phase": "Running"}}]},
        ]
        self.assertEqual(self.p.get("games", {}), [{"peer": "bob", "ports": "",
                         "status": "inactive: party ended; stop the spectator", "watching": True, "playing": False}])

    def test_watch_host_is_the_hosts_watcher_not_a_game(self):
        # a party with watch-host is the host watching the owner; it serves no game, so no spectator is built for it (PR #112 review)
        with patch.object(self.p, "get", return_value=[{"peer": "watch-host", "status": "active: ports 10666/UDP"}]):
            with self.assertRaises(player.PlayerError) as e:
                self.p.act("watch-start", {"peer": "watch-host", "image": "localhost/emesh-doom:12.3.0-abcdef012345"})
        self.assertEqual((e.exception.status, e.exception.code), (400, "bad-peer"))
        self.assertEqual(self.kc.calls, [])

    def test_the_hosts_watcher_is_not_listed_as_a_game(self):
        # the owner's party with watch-host is the host watching them: no Watch button for it (PR #112 verification)
        self.kc.replies = [{"items": [
            {"metadata": {"name": "party-watch-host", "annotations": {"edge-mesh/party-status": "active: ports 10666/UDP"}},
             "data": {"peer": "watch-host", "ports": ""}},
            {"metadata": {"name": "party-bob", "annotations": {"edge-mesh/party-status": "active: ports 10666/UDP"}},
             "data": {"peer": "bob", "ports": ""}}]}, {"items": []}]
        self.assertEqual([g["peer"] for g in self.p.get("games", [])], ["bob"])

    def test_frames_stop_when_the_party_is_no_longer_active(self):
        with patch.object(self.p, "get", return_value=[{"peer": "bob", "status": "inactive: party ended; stop it"}]):
            with self.assertRaises(player.PlayerError) as e:
                self.p.watch_frame("bob")
        self.assertEqual((e.exception.status, e.exception.code), (404, "watch-unavailable"))
        self.assertEqual(self.kc.calls, [])

    def test_play_start_needs_a_game_and_renders_a_private_player_pod(self):
        """#102: the tab plays only a game the player has an active party with, or their own server; one at a time."""
        img = "localhost/emesh-doom:12.3.0-abcdef012345"
        with patch.object(self.p, "get", return_value=[]):
            with self.assertRaises(player.PlayerError) as e:
                self.p.act("play-start", {"peer": "bob", "image": img})
        self.assertEqual(e.exception.code, "not-a-game")
        with self.assertRaises(player.PlayerError) as e:
            self.p.act("play-start", {"peer": "alice", "image": img})   # own game, but no server
        self.assertEqual(e.exception.code, "no-game")
        with patch.object(self.p, "get", return_value=[{"peer": "bob", "status": "active: ports 10666/UDP"}]):
            self.kc.calls.clear()
            self.p.act("play-start", {"peer": "bob", "image": img})
        argv, stdin = self.kc.calls[-1]
        self.assertIn("apply", argv)
        pod = stdin.decode()
        self.assertIn("name: doom-play-bob", pod)
        self.assertIn('"doom.play-bob.svc.cluster.local", "10666", "alice"', pod)
        self.assertNotIn("hostPort", pod)
        self.kc.reply = {"items": [{"metadata": {"name": "doom-play-bob"}}]}
        with patch.object(self.p, "get", return_value=[{"peer": "bob", "status": "active: ports 10666/UDP"}]):
            with self.assertRaises(player.PlayerError) as e:
                self.p.act("play-start", {"peer": "bob", "image": img})
        self.assertEqual(e.exception.code, "play-exists")

    def test_play_waits_for_the_agent_that_plays(self):
        """#211: one player at a time under a name, the person's or their agent's."""
        self.kc.reply = {"items": [{"metadata": {"name": "doom-agent"}}]}
        with patch.object(self.p, "get", return_value=[{"peer": "bob", "status": "active: ports 10666/UDP"}]):
            with self.assertRaises(player.PlayerError) as e:
                self.p.act("play-start", {"peer": "bob", "image": "localhost/emesh-doom:12.3.0-" + "a" * 12})
        self.assertEqual((e.exception.status, e.exception.code), (409, "agent-plays"))

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_the_page_keeps_what_it_said_and_stops_with_a_dead_link(self):
        """#211's review: a poll cleared every message, and an old tab's token locked the new one out."""
        js = Path(__file__).resolve().parent / "console" / "player-static" / "player.js"
        run = """
const fs = require("fs"), els = {}; let asked = 0, timers = 0, answer = [200, { running: false, talk: [] }];
const mk = () => ({ children: [], append() {}, appendChild() {}, replaceChildren() {}, addEventListener() {}, setAttribute() {}, querySelectorAll: () => [] });
global.document = { getElementById: (i) => els[i] ||= mk(), addEventListener() {}, createElement: mk, querySelector: () => null };
let reloads = 0; global.location = { hash: "", pathname: "/", reload() { reloads++; } }; let kept = "t"; global.sessionStorage = { getItem: () => kept, setItem: (k, v) => { kept = v; } }; const on = {}; global.window = { addEventListener: (k, f) => on[k] = f }; global.history = { replaceState(a, b, url) { location.hash = (/#.*/.exec(url) || [""])[0]; } };
global.setInterval = () => 0; global.setTimeout = () => { timers++; return 0; }; global.clearTimeout = () => {};
global.fetch = async () => { asked++; const [s, d] = answer; const r = { status: s, ok: s < 300, json: async () => d, clone: () => r }; return r; };
const T = { running: false, talk: [] }, S = { name: "a", expires_at: 1, node: { nebula: {}, k3s: {} } };
(0, eval)(fs.readFileSync(process.argv[1], "utf8").replace('"use strict";', "") + ";globalThis.X = { toAgent, pollAgent, poll, api, sendKeys, ask, revive: () => { deadLink = false; banner(''); } };");
(async () => {
  const out = {}, say = () => els.banner.textContent; await new Promise((r) => setImmediate(r));
  answer = [409, { error: "no-agent", message: "nobody plays" }]; const sent = X.toAgent("hi"); answer = [409, { error: "no-agent", message: "nobody plays" }]; await sent;
  answer = [200, T]; await X.pollAgent(); out.kept = say();
  answer = [503, { error: "x", message: "no cluster" }]; await X.pollAgent(); out.failed = say(); answer = [200, T]; await X.pollAgent(); out.back = say();
  const real = global.fetch; global.fetch = async () => { throw new Error("refused"); }; await X.poll(); out.cut = say(); global.fetch = real; await X.pollAgent(); out.again = say();
  answer = [429, { error: "locked", message: "wait 10 minutes" }]; timers = 0; await X.poll(); out.locked = [say(), timers]; answer = [200, T]; await X.pollAgent(); out.unlocked = say();
  answer = [401, { error: "token", message: "wrong or expired console token" }]; timers = 0; await X.poll(); out.dead = say(); out.timers = timers;
  const slow = { status: 504, ok: false, json: async () => ({ error: "x", message: "no answer in 15 s" }) }; let end; X.revive(); global.fetch = () => new Promise((r) => { end = r; });
  const before = X.poll(); global.fetch = real; await X.sendKeys("bob", ["ArrowUp"], []); end(slow); await before; out.covered = say();
  X.revive(); await X.sendKeys("bob", ["ArrowUp"], []); out.key = say();
  asked = 0; await X.pollAgent(); await X.sendKeys("bob", ["ArrowUp"], []); await X.api("GET", "games"); out.asked = asked;
  const link = "#t=" + "n".repeat(24); location.hash = link; X.revive(); X.ask("status").catch(() => {});   // a request takes the hash first
  on.hashchange({ newURL: "http://127.0.0.1:1/" + link }); on.hashchange({ newURL: "http://127.0.0.1:1/#other" }); await X.pollAgent(); await X.sendKeys("bob", ["ArrowUp"], []); out.again_from = [reloads, location.hash === link];
  console.log(JSON.stringify(out));
})();"""
        r = subprocess.run(["node", "-e", run, str(js)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual((got["kept"], got["failed"], got["back"], got["timers"], got["asked"]), ("nobody plays", "no cluster", "", 0, 0))
        self.assertIn("Open the console's new link", got["dead"])
        self.assertIn("did not answer", got["cut"])
        self.assertEqual((got["again"], got["locked"], got["unlocked"]), ("", ["wait 10 minutes", 1], ""), "a lock ends by itself: the tab waits for it")
        self.assertIn("link has ended", got["key"], "a key's answer is enough to know it")
        self.assertEqual(got["again_from"], [1, True], "the new link pasted into the same tab loads the page again, with the link in the address")
        self.assertIn("link has ended", got["covered"], "a slow answer from before does not cover it")

    def test_120_the_house_is_accepted_with_a_nickname_and_played_under_it(self):
        """#120: the house match is broadcast: the player accepts it with a nickname of their own and plays under it, never their name."""
        before = len(self.kc.calls)
        for body in ({"peer": "house"}, {"peer": "house", "nick": "alice"}, {"peer": "house", "nick": "robot-a"},
                     {"peer": "house", "nick": "watch-x"}, {"peer": "house", "nick": "Doom Guy"}, {"peer": "house", "nick": 7},
                     {"peer": "bob", "nick": "doomguy"}):
            with self.subTest(body=body), self.assertRaises(player.PlayerError) as e:
                self.p.act("party-accept", body)
            self.assertEqual(e.exception.code, "bad-nick")
        with self.assertRaises(player.PlayerError):
            self.p.act("party-invite", {"peer": "house", "nick": "doomguy"})   # the house invites; a player only accepts it
        self.assertEqual(len(self.kc.calls), before)
        out = self.p.act("party-accept", {"peer": "house", "nick": "doomguy"})
        cm = json.loads(self.kc.calls[-1][1])
        self.assertEqual(cm["data"], {"peer": "house", "ports": "", "nick": "doomguy"})
        self.assertIn("as doomguy", out["message"])
        self.assertIn("a view through your eyes", out["message"])
        img = "localhost/emesh-doom:12.3.0-abcdef012345"
        self.kc.replies = [{"items": []}, {"data": {"peer": "house", "nick": "doomguy"}}]   # no game pod yet, then its consent
        with patch.object(self.p, "get", return_value=[{"peer": "house", "status": "active: ports 10666/UDP"}]):
            self.p.act("play-start", {"peer": "house", "image": img})
        pod = self.kc.calls[-1][1].decode()
        self.assertIn('"doom.house.svc.cluster.local", "10666", "doomguy"', pod)
        self.assertNotIn('"alice"', pod)
        self.kc.replies = [{"items": []}, {"data": {"peer": "house"}}]      # an accept from before #120: no nickname, no game
        with patch.object(self.p, "get", return_value=[{"peer": "house", "status": "active: ports 10666/UDP"}]):
            with self.assertRaises(player.PlayerError) as e:
                self.p.act("play-start", {"peer": "house", "image": img})
        self.assertEqual(e.exception.code, "no-nick")
        self.kc.calls.clear()
        with self.assertRaises(player.PlayerError) as e:   # PR #146 review: a spectator would join the house as watch-alice
            self.p.act("watch-start", {"peer": "house", "image": img})
        self.assertEqual((e.exception.code, self.kc.calls), ("bad-peer", []))
        self.assertIn("nick", next(a for a in self.p.get("actions", {}) if a["verb"] == "party-accept")["params"])

    def test_keys_are_only_the_games_and_go_to_the_own_pod(self):
        for bad in ({"down": ["`"]}, {"down": ["Enter"]}, {"down": ["a"]}, {"text": "kill"}, {"down": ["ArrowUp"] * 9}, {"down": "ArrowUp"}):
            with self.assertRaises(player.PlayerError) as e:
                self.p.keys("bob", bad)
            self.assertEqual(e.exception.code, "bad-keys", bad)
        self.assertEqual(self.kc.calls, [])   # refused before any cluster call
        pod = {"metadata": {"name": "doom-play-bob"}, "spec": {"nodeName": "bob-node", "containers": [{"env": [
            {"name": "WATCH_TOKEN", "value": "a" * 64}]}]}, "status": {"phase": "Running", "podIP": "10.42.1.5"}}
        self.kc.reply = {"items": [pod]}
        with patch.object(self.p, "get", return_value=[{"peer": "bob", "status": "active: ports 10666/UDP"}]):
            with self.assertRaises(player.PlayerError) as e:   # on another node than this player's: never reached
                self.p.keys("bob", {"down": ["ArrowUp"]})
        self.assertEqual(e.exception.code, "play-unavailable")

    def test_the_pod_endpoint_is_reused_for_a_few_seconds_only(self):
        """A frame or a key does not ask the API each time (a tab would get one frame a second); after ENDPOINT_TTL, or play-stop, it asks again."""
        with patch.object(self.p, "_lookup", return_value=("10.42.1.5", "a" * 64)) as look:
            self.p._endpoint("play", "bob"); self.p._endpoint("play", "bob")
            self.assertEqual(look.call_count, 1)
            self.now[0] += player.ENDPOINT_TTL
            self.p._endpoint("play", "bob")
            self.assertEqual(look.call_count, 2)
            self.p.act("play-stop", {"peer": "bob"})
            self.p._endpoint("play", "bob")
            self.assertEqual(look.call_count, 3)
            self.p._endpoint("watch", "bob")   # a spectator is another pod
            self.assertEqual(look.call_count, 4)

    def test_a_game_client_left_behind_keeps_a_row_and_nothing_starts_on_an_ended_party(self):
        """PR #114 review: a play pod whose party ended stays on the page (to leave it); play-start and watch-start need an active party."""
        with patch.object(self.p, "_watch_pods", return_value=[]), \
                patch.object(self.p, "_play_pods", return_value=[{"metadata": {"name": "doom-play-bob"}}]), \
                patch.object(self.p, "_pod", return_value=None):
            self.kc.reply = {"items": [{"metadata": {"name": "party-bob", "annotations": {"edge-mesh/party-status": "inactive: closed"}},
                                        "data": {"peer": "bob", "ports": ""}}]}
            rows = self.p.get("games", [])
        self.assertEqual(rows, [{"peer": "bob", "ports": "", "status": "inactive: party ended; leave the game", "watching": False,
                                 "playing": True}])
        img = "localhost/emesh-doom:12.3.0-abcdef012345"
        with patch.object(self.p, "get", return_value=rows):
            for verb in ("play-start", "watch-start"):
                with self.assertRaises(player.PlayerError) as e:
                    self.p.act(verb, {"peer": "bob", "image": img})
                self.assertEqual(e.exception.code, "not-a-game", verb)

    def test_a_pod_not_ready_is_remembered_too(self):
        """A tab asks 10 times a second: a 'not ready' answer is kept ENDPOINT_TTL seconds, not 5 kubectl calls each time."""
        with patch.object(self.p, "_lookup", side_effect=player.PlayerError(404, "play-unavailable", "not ready")) as look:
            for _ in range(5):
                with self.assertRaises(player.PlayerError):
                    self.p._endpoint("play", "bob")
            self.assertEqual(look.call_count, 1)
            self.now[0] += player.ENDPOINT_TTL
            with self.assertRaises(player.PlayerError):
                self.p._endpoint("play", "bob")
            self.assertEqual(look.call_count, 2)

    def test_the_three_key_lists_are_one(self):
        """The page, the player's daemon and the pod each check the keys: the three lists must say the same (PR #114 review)."""
        import ast, re as _re
        pod = Path(__file__).resolve().parent / "doom" / "watch_stream.py"
        import importlib.util
        spec = importlib.util.spec_from_file_location("watch_stream_keys", pod)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        keys = mod.KEYS
        js = (Path(__file__).resolve().parent / "console" / "player-static" / "player.js").read_text()
        page = set(ast.literal_eval("[" + _re.search(r"const PLAY_KEYS = new Set\(\[(.*?)\]\)", js).group(1) + "]"))
        self.assertEqual(set(keys), player.PLAY_KEYS)
        self.assertEqual(page, player.PLAY_KEYS)
        for never in ("`", "Enter", "Escape", "Tab", "a", "t", "y"):
            self.assertNotIn(never, player.PLAY_KEYS)

    def test_agent_keys_match_seat_keys(self):
        import importlib.util
        seat_path = Path(__file__).resolve().parent / "doom" / "seat.py"
        spec = importlib.util.spec_from_file_location("doom_seat_keys", seat_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(set(mod.KEYS), player.AGENT_KEYS)

    def test_pm04_party_mutations_are_validated_and_scoped(self):
        self.p.act("party-invite", {"peer": "bob", "ports": "10666/UDP"})
        argv, stdin = self.kc.calls[-1]
        self.assertEqual(argv[3:], ["apply", "-n", "play-alice", "-f", "-"])
        obj = json.loads(stdin)
        self.assertEqual(obj["metadata"]["name"], "party-bob")
        self.assertEqual(obj["metadata"]["labels"], {"edge-mesh/party-consent": "yes"})
        before = len(self.kc.calls)
        for body in ({"peer": "bob;whoami"}, {"peer": "alice"}, {"peer": "bob", "ports": "1/UDP,99999/TCP"}, {"peer": "bob", "extra": "x"}):
            with self.subTest(body=body), self.assertRaises(player.PlayerError):
                self.p.act("party-accept", body)
        self.assertEqual(len(self.kc.calls), before)
        self.p.act("party-leave", {})
        self.assertEqual(self.kc.calls[-1][0][3:], ["delete", "configmaps", "-n", "play-alice", "-l", "edge-mesh/party-consent", "--ignore-not-found", "--wait=false"])

    def test_pm03_api_redacts_token_pem_and_node_key_path(self):
        leaked = "-----BEGIN PRIVATE KEY-----\nsecret\n-----END PRIVATE KEY----- " + jwt() + " /etc/nebula/host.key"
        self.kc.reply = {"items": [{"message": leaked}]}
        status, data = self.request("/api/v1/events")
        self.assertEqual(status, 200)
        for secret in ("BEGIN PRIVATE KEY", jwt(), "/etc/nebula"):
            self.assertNotIn(secret.encode(), data)

    def test_pm04_handwritten_host_action_is_forbidden(self):
        before = len(self.kc.calls)
        status, data = self.request("/api/v1/verbs")
        self.assertEqual(status, 200)
        self.assertTrue(data)
        self.assertTrue(all(not v["allowed"] for v in json.loads(data)))
        status, _ = self.request("/api/v1/actions/kick", "POST", body={"peer": "bob"})
        self.assertEqual(status, 403)
        self.assertEqual(len(self.kc.calls), before)

    def test_pm05_host_and_origin_checks_block_rebinding(self):
        status, _ = self.request("/api/v1/health", host=f"evil.example:{self.port}")
        self.assertEqual(status, 403)
        status, _ = self.request("/api/v1/health", origin="https://evil.example")
        self.assertEqual(status, 403)
        status, data = self.request("/api/v1/verbs")
        self.assertEqual(status, 200)
        self.assertNotIn(b"system:serviceaccount", data)


class AgentTalk(unittest.TestCase):
    """#210: the page leaves a line for the agent and shows what it says; it can do nothing else with it."""

    setUp, request = PlayerTest.setUp, PlayerTest.request

    def test_the_page_and_the_agent_talk_through_files(self):
        import seat_talk
        self.p.talk = t = seat_talk.Talk(self.home / "seat")
        self.assertEqual(json.loads(self.request("/api/v1/agent")[1]), {"running": False, "talk": []})
        self.assertEqual(self.request("/api/v1/agent", "POST", body={"text": "hi"})[0], 409, "nobody plays: nothing is left for later")
        t.start()
        self.assertEqual(self.request("/api/v1/agent", "POST", body={"text": "play\nsafe"})[0], 202)
        for bad in ({"text": ""}, {"text": "x" * 501}, {"text": 5}, {"text": "a", "do": "go"}, ["a"]):
            self.assertEqual(self.request("/api/v1/agent", "POST", body=bad)[0], 400, str(bad)[:40])
        self.assertEqual(t.inbox(), ["play safe"])
        self.assertEqual(t.inbox(), [], "read once")
        t.say("agent", "I killed one!", str(self.home / "seat" / "20261223-210000-frag-1.png"))
        got = json.loads(self.request("/api/v1/agent")[1])
        self.assertEqual((got["running"], got["talk"][0]["text"], got["talk"][0]["picture"]), (True, "I killed one!", "20261223-210000-frag-1.png"))
        (self.home / "seat" / "20261223-210000-frag-1.png").write_bytes(b"PNG")
        self.assertEqual(self.request("/api/v1/agent/picture/20261223-210000-frag-1.png"), (200, b"PNG"))
        for bad in ("talk.jsonl", "..%2f..%2fkubeconfig", "20261223-210000-frag-2.png"):
            self.assertEqual(self.request("/api/v1/agent/picture/" + bad)[0], 404, bad)
        self.assertEqual((self.home / "seat" / "talk.jsonl").stat().st_mode & 0o777, 0o600)
        t.leave("late")
        t.start()
        self.assertEqual((t.inbox(), t.last()), ([], []), "a new agent does not obey what was left for the old one")

    def test_agent_pod_lease_keys_and_frame_enforced_for_own_node(self):
        import seat_talk
        self.p.talk = t = seat_talk.Talk(self.home / "seat2")
        t.start()
        # No doom-agent pod -> lease/keys/frame return 404
        self.assertEqual(self.request("/api/v1/agent/lease", "POST", body={"controller": "human"})[0], 404)
        self.assertEqual(self.request("/api/v1/agent/keys", "POST", body={"hold": ["forward"]})[0], 404)
        self.assertEqual(self.request("/api/v1/agent/frame")[0], 404)
        # Pod on another node -> refused (404, D7)
        wrong = {"metadata": {"name": "doom-agent"}, "spec": {"nodeName": "bob"}, "status": {"phase": "Running"}}
        self.kc.reply = {"items": [wrong]}
        self.now[0] += 10
        got = json.loads(self.request("/api/v1/agent")[1])
        self.assertNotIn("pod", got)
        self.assertEqual(self.request("/api/v1/agent/lease", "POST", body={"controller": "human"})[0], 404)
        # Pod Running on alice's own node
        mine = {"metadata": {"name": "doom-agent"}, "spec": {"nodeName": "alice"}, "status": {"phase": "Running"}}
        self.kc.replies = [{"items": [mine]}, {"controller": "agent", "epoch": 0, "at": 0.0}]
        self.now[0] += 10
        got = json.loads(self.request("/api/v1/agent")[1])
        self.assertEqual((got["pod"], got["controller"]), (True, "agent"))
        # Keys refused before human takes lease (409), invalid keys refused (400)
        self.assertEqual(self.request("/api/v1/agent/keys", "POST", body={"hold": ["forward"]})[0], 409)
        for bad in ({"hold": ["Enter"]}, {"hold": ["`"]}, {"hold": ["forward"] * 9}, {"hold": "forward"}):
            self.assertEqual(self.request("/api/v1/agent/keys", "POST", body=bad)[0], 400, bad)
        # Invalid lease payload -> 400
        self.assertEqual(self.request("/api/v1/agent/lease", "POST", body={"controller": "root"})[0], 400)
        # Take over lease -> 200, writes /manual to talk inbox, allows keys
        class FakeHand:
            def __init__(self): self.active, self.sent = False, []
            def on(self): return self.active
            def take(self): self.active = True; return True
            def give(self): self.active = False
            def hold(self, ks): self.sent.append(ks); return self.active
        class FakeStream:
            def latest(self): return b"\x89PNG\r\n\x1a\nfake"
        self.p._agent_hand = fh = FakeHand()
        self.p._agent_stream = FakeStream()
        self.kc.replies = [{"items": [mine]}, {"controller": "agent", "epoch": 0}, {"controller": "human", "epoch": 1}]
        st, body = self.request("/api/v1/agent/lease", "POST", body={"controller": "human"})
        self.assertEqual((st, json.loads(body)), (200, {"ok": True, "controller": "human"}))
        self.assertTrue(fh.active)
        self.assertEqual(t.inbox(), ["/manual"])
        self.assertEqual(self.request("/api/v1/agent/keys", "POST", body={"hold": ["forward", "fire"]})[0], 200)
        self.assertEqual(fh.sent, [["forward", "fire"]])
        # Live PNG frame route
        self.assertEqual(self.request("/api/v1/agent/frame?x=1")[0], 400)
        st, img = self.request("/api/v1/agent/frame")
        self.assertEqual((st, img[:8]), (200, b"\x89PNG\r\n\x1a\n"))
        # Hand back lease -> 200, closes hand, leaves /auto
        self.kc.replies = [{"items": [mine]}, {"controller": "human", "epoch": 1}, {"controller": "agent", "epoch": 2}]
        st, body = self.request("/api/v1/agent/lease", "POST", body={"controller": "agent"})
        self.assertEqual((st, json.loads(body)), (200, {"ok": True, "controller": "agent"}))
        self.assertFalse(fh.active)
        self.assertEqual(t.inbox(), ["/auto"])


class InstallKubeconfigTest(unittest.TestCase):
    def test_installs_atomic_user_owned_0600_file_and_refuses_symlink_dir(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            src = root / "bundle-kubeconfig"
            src.write_text(kubeconfig())
            home = root / "home"
            home.mkdir()
            target = player.install_kubeconfig(src, home, os.getuid(), os.getgid())
            self.assertEqual(target.read_text(), src.read_text())
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            self.assertEqual(target.stat().st_uid, os.getuid())
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); home = root / "home"; home.mkdir()
            outside = root / "outside"; outside.mkdir()
            (home / ".config").symlink_to(outside, target_is_directory=True)
            src = root / "bundle-kubeconfig"; src.write_text(kubeconfig())
            with self.assertRaises(OSError):
                player.install_kubeconfig(src, home, os.getuid(), os.getgid())


if __name__ == "__main__":
    unittest.main()
