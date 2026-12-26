#!/usr/bin/env python3
"""The seat of an agent (#210): the orders the robot takes (doom/seat.py), and the MCP server an agent speaks to (seat_mcp.py)."""
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "doom")]
import seat  # noqa: E402
os.environ["LC_ALL"] = "C"   # the words of the tests, whatever the machine speaks
import seat_agent  # noqa: E402
import seat_mcp  # noqa: E402
import seat_talk  # noqa: E402
import seat_web  # noqa: E402


class Guide:
    """routes.Guide's part the seat uses."""

    def __init__(self):
        self.items = [{"name": "medikit"}, {"name": "super shotgun"}, {"name": "medikit"}]
        self.order, self.goal, self.points, self.left, self.here = None, 1, [(0, 0)], {2: 5.0}, None
        self.grid = types.SimpleNamespace(costs=lambda x, y: ({"c": 100.4}, {}), beside=lambda it, far: "c")

    def on(self, k, x, y): return k == self.here
    def thing(self, k): return self.items[k]
    def place(self, k): return 100, 0


class Orders(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.t, self.g = [1000.0], Guide()
        self.s = seat.Seat(self.g, str(self.d / "order"), str(self.d / "seat.json"), clock=lambda: self.t[0],
                           manual_file=str(self.d / "manual"), lease_file=str(self.d / "lease.json"))

    def give(self, **o):
        f = self.d / "new"
        f.write_text(json.dumps(o))
        os.utime(f, (self.t[0], self.t[0]))
        os.replace(f, self.d / "order")

    def test_only_an_order_of_the_list_is_taken(self):
        p = self.s.places
        self.assertEqual(sorted(p), ["medikit-1", "medikit-2", "super-shotgun-1"])
        self.assertEqual(seat.parse('{"do": "go", "to": "medikit-2", "seconds": 5}', p), {"do": "go", "to": "medikit-2", "seconds": 5.0})
        for bad in ("x", "[]", '{"do": "quit"}', '{"do": "go"}', '{"do": "go", "to": "exit"}', '{"do": "go", "to": ["medikit-1"]}', '{"do": "hunt", "seconds": 31}',
                    '{"do": "hunt", "seconds": 1}', '{"do": "hunt", "seconds": true}', '{"do": "hunt", "seconds": NaN}', '{"do": "hunt", "say": "hi"}', '{"do": ["go"]}'):
            with self.assertRaises(ValueError, msg=bad):
                seat.parse(bad, p)

    def test_an_order_goes_to_its_place_and_ends_there(self):
        self.give(do="go", to="medikit-2", seconds=10)
        self.assertEqual(self.s.step((0, 0, 0), {})["to"], "medikit-2")
        self.assertEqual(self.g.order, ("go", 2))
        self.assertEqual((self.g.goal, self.g.points), (None, []), "the way it was on is dropped")
        self.assertNotIn(2, self.g.left, "told to go there, taken before or not")
        self.g.here = 2
        self.assertIsNone(self.s.step((0, 0, 0), {}))
        self.assertIsNone(self.g.order)
        self.assertEqual(self.s.last["ended"], "reached")

    def test_an_order_ends_with_its_time_and_with_its_player(self):
        self.give(do="hold", seconds=5)
        self.assertTrue(self.s.step(None, None))
        self.t[0] += 5
        self.assertIsNone(self.s.step(None, None), "an agent that went away leaves the player to its own brain")
        self.assertEqual(self.s.last["ended"], "time")
        self.give(do="hunt", seconds=5)
        self.assertIsNone(self.s.step(None, {"dead": True}))
        self.assertEqual(self.s.last["ended"], "died")

    def test_a_bad_order_changes_nothing_and_an_old_one_is_not_obeyed(self):
        self.give(do="hunt", seconds=20)
        self.s.step(None, None)
        self.give(do="fly")
        self.assertEqual(self.s.step(None, None)["do"], "hunt")
        self.assertIn("refused", self.s.last["ended"])
        late = seat.Seat(self.g, str(self.d / "order"), str(self.d / "seat.json"), clock=lambda: self.t[0] + 60)
        self.give(do="hunt", seconds=20)
        self.assertIsNone(late.step(None, None))

    def test_it_tells_what_the_player_knows(self):
        b = types.SimpleNamespace(state="explore", tick=50, seen_at=40, fps=5)
        self.s.hear(["pickup"])
        out = self.s.tell(b, (0, 0, 0), {"health": 80, "weapon": "pistol"}, 0)
        self.assertEqual((out["health"], out["foe_in_sight"], out["foe_last_seen_s"]), (80, False, 2.0))
        self.assertEqual(out["places"][0]["side"], "ahead")
        self.assertEqual([p["id"] for p in out["places"] if "taken_s" in p], ["medikit-2"])
        self.assertEqual(json.loads((self.d / "seat.json").read_text()), out)
        self.assertIsNone(self.s.tell(b, None, {}, 0), "at most twice a second")
        b.seen_at = -99
        self.assertIsNone(self.s.tell(b, None, {}, 0, force=True)["foe_last_seen_s"], "after a death: nobody seen in this life")


    def test_the_picture_of_a_kill_has_the_foe_in_it_and_only_the_last_ones_stay(self):
        self.s.shots = str(self.d / "shots")
        frame = lambda v: bytes([v]) * (320 * 200 * 3)  # noqa: E731
        for v, foes in ((1, 0), (2, 1), (3, 0)):
            self.s.look(frame(v), foes)
        self.s.hear(["frag"])
        got = (self.d / "shots" / "frag-1.png").read_bytes()
        self.assertEqual(got, seat.png(frame(2)))
        self.assertEqual(got[16:24], (640).to_bytes(4, "big") + (400).to_bytes(4, "big"))
        for _ in range(9):
            self.s.hear(["frag"])
        self.assertEqual(len(list((self.d / "shots").iterdir())), seat.SHOTS)


    def test_a_count_misread_for_a_moment_is_not_another_kill(self):
        self.s.shots = str(self.d / "shots")
        self.s.look(bytes(320 * 200 * 3), 1)
        for frags, events in ((12, []), (13, ["frag"]), (12, ["self-kill"]), (13, ["frag"]), (14, ["frag"])):
            self.t[0] += 1
            self.s.hear(events, frags)
        self.assertEqual(self.s.kills, 2)

    def test_human_lease_drops_active_order_and_refuses_late_ones(self):
        b = types.SimpleNamespace(state="explore", tick=50, seen_at=40, fps=5)
        lease = str(self.d / "lease.json")
        self.give(do="go", to="medikit-2", seconds=10)
        self.assertEqual(self.s.step((0, 0, 0), {})["to"], "medikit-2")
        st = seat.set_lease("human", lease, clock=lambda: self.t[0])
        self.assertEqual((st["controller"], st["epoch"]), ("human", 1))
        self.assertIsNone(self.s.step((0, 0, 0), {}))
        self.assertIsNone(self.g.order)
        self.assertEqual(self.s.last["ended"], "human")
        told = self.s.tell(b, (0, 0, 0), {"health": 90}, 0, force=True)
        self.assertEqual((told["controller"], told["lease_epoch"], told["person_plays"]), ("human", 1, True))
        # Late order written while human holds lease is consumed and refused, never replayed on handover
        self.t[0] += 1
        self.give(do="hunt", seconds=10)
        self.assertIsNone(self.s.step((0, 0, 0), {}))
        self.assertEqual(self.s.last["ended"], "refused: human holds the lease")
        st2 = seat.set_lease("agent", lease, clock=lambda: self.t[0])
        self.assertEqual((st2["controller"], st2["epoch"]), ("agent", 2))
        self.assertIsNone(self.s.step((0, 0, 0), {}), "late order refused during human lease must not replay")
        self.t[0] += 1
        self.give(do="hold", seconds=8)
        self.assertEqual(self.s.step((0, 0, 0), {})["do"], "hold")


class Mcp(unittest.TestCase):
    def setUp(self):
        self.ran = []

        def run(argv, input=None, **kw):
            self.ran.append((argv, input))
            return types.SimpleNamespace(returncode=0, stdout='{"health": 100, "places": []}', stderr="")
        self.seat = seat_mcp.Seat(["pod"], run=run)
        real = seat_mcp.time
        self.addCleanup(setattr, seat_mcp, "time", real)
        seat_mcp.time = types.SimpleNamespace(sleep=lambda s: None, monotonic=real.monotonic, strftime=real.strftime)

    def ask(self, method, **params):
        return seat_mcp.answer(self.seat, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})

    def test_it_speaks_mcp(self):
        self.assertEqual(self.ask("initialize", protocolVersion="2025-06-18")["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(self.ask("initialize", protocolVersion="1999-01-01")["result"]["protocolVersion"], seat_mcp.VERSIONS[0])
        self.assertEqual([t["name"] for t in self.ask("tools/list")["result"]["tools"]], ["look", "order", "wait", "picture"])
        self.assertIsNone(seat_mcp.answer(self.seat, {"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(self.ask("resources/list")["error"]["code"], -32601)
        self.assertEqual(self.ask("tools/call", name="shell")["error"]["code"], -32602)

    def test_what_an_agent_says_never_reaches_a_command_line(self):
        evil = "x; rm -rf / $(id)"
        self.ask("tools/call", name="order", arguments={"do": "go", "to": evil, "seconds": evil})
        self.assertEqual([a[-1] for a, _ in self.ran], [seat_mcp.WRITE, seat_mcp.READ])
        self.assertIn(evil, self.ran[0][1])
        self.assertTrue(self.ask("tools/call", name="order", arguments={"do": "quit"})["result"]["isError"])
        self.assertEqual(len(self.ran), 2, "an order that is not one: nothing is run")

    def test_a_picture_is_one_of_its_own_and_nothing_else(self):
        for bad in ("../../etc/passwd", "frag-", "frag-1/../x", "now;id"):
            self.assertTrue(self.ask("tools/call", name="picture", arguments={"id": bad})["result"]["isError"], bad)
        self.assertEqual(self.ran, [])

    def test_a_kill_comes_with_its_picture(self):
        import base64
        says = [{"pictures": []}, {"pictures": []}, {"pictures": [{"id": "frag-1", "ago": 0.2}], "places": []}]
        img = base64.b64encode(seat.png(bytes(320 * 200 * 3))).decode()
        self.seat.run = lambda argv, input=None, **kw: types.SimpleNamespace(returncode=0, stderr="", stdout=img if argv[-1] == seat_mcp.SHOT else json.dumps(says.pop(0)))
        self.seat.folder = tempfile.mkdtemp()
        c = self.ask("tools/call", name="wait", arguments={"seconds": 5})["result"]["content"]
        self.assertEqual([x["type"] for x in c], ["text", "text", "image"])
        self.assertEqual(len(list(Path(self.seat.folder).glob("*frag-1.png"))), 1)

    def test_a_picture_that_cannot_be_saved_is_still_shown_and_a_saved_one_is_private(self):
        import base64
        img = base64.b64encode(seat.png(bytes(320 * 200 * 3))).decode()
        self.seat.run = lambda *a, **k: types.SimpleNamespace(returncode=0, stderr="", stdout=img)
        d = Path(tempfile.mkdtemp())
        self.seat.folder = str(d / "new")
        self.seat.picture("now")
        self.assertEqual((d / "new").stat().st_mode & 0o777, 0o700)
        self.assertEqual(next((d / "new").iterdir()).stat().st_mode & 0o777, 0o600)
        (d / "file").touch()
        self.seat.folder = str(d / "file")
        self.assertEqual(self.ask("tools/call", name="picture")["result"]["content"][-1]["type"], "image")
        self.assertTrue(self.ask("tools/call", name="order", arguments=["x"])["result"]["isError"])

    def test_wait_tells_the_death_of_the_next_life_too(self):
        lives = [True, True, False, False, True, False]
        self.seat.look = lambda: {"dead": lives.pop(0), "pictures": []}
        self.assertTrue(self.seat.wait(30)[0]["dead"])
        self.assertEqual(lives, [False])

    def test_the_two_sides_have_the_same_orders(self):
        self.assertEqual(seat_mcp.DO, seat.DO)

    def test_a_broken_line_is_answered_and_the_next_one_too(self):
        r = subprocess.run([sys.executable, str(HERE / "seat_mcp.py"), "--exec", "false"], input='x\n{"jsonrpc":"2.0","id":7,"method":"ping"}\n',
                           capture_output=True, text=True, timeout=20)
        self.assertEqual([json.loads(x).get("id") for x in r.stdout.splitlines()], [None, 7])

    def test_order_is_refused_while_human_holds_lease(self):
        def run(argv, input=None, **kw):
            self.ran.append((argv, input))
            if argv[-1] == seat_mcp.LEASE:
                return types.SimpleNamespace(returncode=0, stdout='{"controller":"human","epoch":1,"at":1.0}', stderr="")
            return types.SimpleNamespace(returncode=0, stdout=json.dumps({
                "health": 100, "controller": "human", "last_order": {"do": None, "ended": "refused: human holds the lease"}, "places": []}), stderr="")
        self.seat.run = run
        self.assertEqual(self.seat.lease("human")["controller"], "human")
        self.assertEqual(self.ran[-1][0][-1], seat_mcp.LEASE)
        r = self.ask("tools/call", name="order", arguments={"do": "hunt", "seconds": 5})["result"]
        self.assertTrue(r["isError"])
        self.assertIn("human holds the control lease", r["content"][0]["text"])


class Agent(unittest.TestCase):
    """seat_agent.py: what the person writes goes first; what happened is the game's word; the money has an end."""

    def setUp(self):
        self.said, self.shown, self.asked, self.orders, self.t = [], [], [], [], [0.0]
        self.view = {"health": 100, "frags": 0, "dead": False, "order": None, "pictures": [], "places": []}
        me = self

        class S:
            def look(self): return dict(me.view)
            def order(self, a): me.orders.append(a)
            def picture(self, n): return "QUJD", f"/x/{n}.png"

        class M:
            spent, asks, priced = 0.0, 0, True
            def ask(self, messages):
                if me.reply is None:
                    raise RuntimeError("the model's service answered 401")
                me.asked.append(messages[-1]["content"])
                return dict(me.reply)
        self.reply, self.model = {"do": "hunt", "seconds": 5}, M()
        self.p = seat_agent.Player(S(), self.model, self.said.append, lambda *a: self.shown.append(a), max_usd=0.1, clock=lambda: self.t[0])

    def test_what_the_person_writes_goes_to_the_model_and_its_answer_comes_back(self):
        self.reply = {"do": "retreat", "seconds": 5, "say": "On my way\nto the medikit."}
        self.view["order"] = {"do": "hunt"}
        self.p.asked = 0.0
        self.p.once([])
        self.assertEqual(self.asked, [], "an order is in force and nobody wrote")
        self.p.once(["get health"])
        self.assertIn("person: get health", self.asked[0])
        self.assertEqual(self.said, ["On my way to the medikit."])
        self.assertEqual(self.orders, [{"do": "retreat", "seconds": 5}], "what it says is not part of the order")

    def test_a_kill_is_told_by_the_game_with_its_picture_once(self):
        self.p.once([])
        self.view.update(frags=1, pictures=[{"id": "frag-1", "ago": 0.3}])
        self.p.once([])
        self.p.once([])
        self.assertEqual([x[2] for x in self.shown], ["/x/frag-1.png"])
        self.assertIn("1 in this match", self.shown[0][0])

    def test_it_speaks_of_kills_in_two_languages(self):
        self.assertEqual(set(seat_agent.WORDS["en"]), set(seat_agent.WORDS["es"]))

    def test_it_stops_asking_at_its_limit_and_says_so_once(self):
        self.model.spent = 0.1
        for _ in range(3):
            self.t[0] += 10
            self.p.once([])
        self.assertEqual((self.asked, len(self.said)), ([], 1))
        self.assertIn("my limit", self.said[0])

    def test_a_service_that_refuses_is_told_once_and_asked_less(self):
        self.reply = None
        asked = 0
        for _ in range(60):
            self.t[0] += 1
            before = self.p.asked
            self.p.once([])
            asked += self.p.asked != before
        self.assertEqual(len(self.said), 1)
        self.assertIn("401", self.said[0])
        self.assertLess(asked, 10)
        self.reply = {"do": "hunt", "seconds": 5}
        self.t[0] += 31
        self.p.once([])
        self.assertEqual(self.orders, [{"do": "hunt", "seconds": 5}])

    def test_with_no_price_the_questions_are_what_ends(self):
        self.model.priced, self.model.asks = False, 600
        for _ in range(3):
            self.t[0] += 10
            self.p.once([])
        self.assertEqual(self.asked, [])
        self.assertEqual(len(self.said), 2)
        self.assertIn("--max-asks", self.said[0])

    def test_a_service_that_said_a_cost_once_goes_on_being_one(self):
        import io
        real = seat_agent.urllib.request.urlopen
        self.addCleanup(setattr, seat_agent.urllib.request, "urlopen", real)
        def model(*bodies):
            m, left = seat_agent.Model("https://x.example/v1", "m", "k"), list(bodies)
            def fake(*a, **k):
                b = left.pop(0)
                if b is None:
                    raise TimeoutError
                return io.BytesIO(json.dumps(b).encode())
            seat_agent.urllib.request.urlopen = fake
            for _ in bodies:
                try:
                    m.ask([])
                except RuntimeError:
                    pass
            return m
        good = {"choices": [{"message": {"tool_calls": [{"function": {"arguments": '{"do": "hunt"}'}}]}}]}
        m = model(good | {"usage": {"cost": 0.01}}, {"error": "x"}, good)
        self.assertEqual((m.priced, m.spent, m.asks), (True, 0.01, 3))
        self.assertFalse(model(good).priced)
        m = model(*[None] * 6)
        self.assertEqual((m.priced, m.asks), (False, 6), "never answered: the questions are counted")

    def test_a_cut_off_answer_is_no_order_and_no_crash(self):
        import http.client
        real = seat_agent.urllib.request.urlopen
        self.addCleanup(setattr, seat_agent.urllib.request, "urlopen", real)
        for wrong in (http.client.IncompleteRead(b"x"), http.client.BadStatusLine("x")):
            def fail(*a, **k):
                raise wrong
            seat_agent.urllib.request.urlopen = fail
            with self.assertRaises(RuntimeError):
                seat_agent.Model("https://x.example/v1", "m", "k").ask([])

    def test_a_key_is_never_asked_for_on_the_command_line(self):
        env = {k: v for k, v in os.environ.items() if k != "OPENROUTER_API_KEY"}
        r = subprocess.run([sys.executable, str(HERE / "seat_agent.py")], capture_output=True, text=True, env=env, timeout=20)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn('"--key"', (HERE / "seat_agent.py").read_text())

    def test_intent_recognizes_bilingual_takeover_and_never_tactical_orders(self):
        for phrase in ("stop, I'll drive", "Stop, I drive!", "step aside, I drive", "step aside", "let me take over",
                       "give me control", "I have the wheel", "my turn", "pará, lo manejo yo", "para que manejo yo",
                       "dejame manejar", "dejame el bot", "yo manejo", "tomo el control", "juego yo", "mi turno"):
            self.assertEqual(seat_agent.intent(phrase), "manual", phrase)
        for phrase in ("your turn", "you drive", "you play", "ok, take it back", "keep playing", "play again",
                       "resume playing", "back to auto", "all yours", "seguí vos", "segui jugando", "jugá vos",
                       "maneja vos", "tu turno", "retomá", "volvé a jugar", "listo, todo tuyo"):
            self.assertEqual(seat_agent.intent(phrase), "auto", phrase)
        for tactical in ("hold the red door for 10 seconds", "stop shooting rockets", "stop going to medikit-1",
                         "wait there until I say", "play safe and get health", "go to super-shotgun-1",
                         "jugá seguro y buscá vida", "no dispares cohetes", "stop", "wait"):
            self.assertIsNone(seat_agent.intent(tactical), tactical)

    def test_human_lease_spends_zero_model_calls_and_yield_tool_hands_over(self):
        self.view["controller"] = "human"
        self.t[0] += 10
        self.p.once([])
        self.p.once(["status?"])
        self.assertEqual(self.asked, [], "zero model calls while human holds the lease")
        self.assertIn("You play", self.said[-1])
        # Model-triggered yield fallback (control: "yield") hands over without sending an order
        self.view["controller"] = "agent"
        yielded = []
        self.p.on_yield = lambda: yielded.append(True)
        self.reply = {"do": "hold", "seconds": 5, "control": "yield", "say": "Stepping aside, all yours."}
        self.t[0] += 10
        self.p.once(["please let me try the next corner"])
        self.assertTrue(self.p.manual)
        self.assertEqual(yielded, [True])
        self.assertEqual(self.orders, [], "yield must not issue a tactical order")
        self.assertEqual(self.said[-1], "Stepping aside, all yours.")


class ByHand(unittest.TestCase):
    """seat.py keys: a person's keys, and nothing left pressed."""

    def run_it(self, lines, times):
        flag, did, clock = Path(tempfile.mkdtemp()) / "manual", [], iter(times)
        seen = []
        def feed():
            for l in lines:
                seen.append(seat.by_hand(str(flag)))
                yield l
        seat.hand(feed(), lambda argv: did.append(" ".join(argv[1:])), str(flag), lambda: next(clock))
        self.assertTrue(all(seen))
        self.assertFalse(flag.exists())
        return did

    def test_presses_what_is_held_and_lets_go_at_the_end(self):
        self.assertEqual(self.run_it([b'["forward", "fire"]', b'["forward"]', b"x", b'["rm -rf", 5, "forward"]'], range(9)),
                         ["keydown Control_L keydown Up", "keyup Control_L", "keyup Up"])

    def test_keys_nobody_repeats_are_let_go(self):
        self.assertEqual(self.run_it([b'["left"]', None, None], [0, 0, 1, 2]), ["keydown Left", "keyup Left"])

    def test_the_flag_goes_stale(self):
        import os
        f = Path(tempfile.mkdtemp()) / "m"
        self.assertFalse(seat.by_hand(str(f)))
        f.touch()
        self.assertTrue(seat.by_hand(str(f)))
        os.utime(f, (1, 1))
        self.assertFalse(seat.by_hand(str(f)))


class Web(unittest.TestCase):
    """seat_web.py: the page on this machine, behind the token of its link."""

    def ask(self, method, path, body=None, token=None, host=None):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request(method, path, body, {"Authorization": "Bearer " + (token or self.token), **({"Host": host} if host else {})})
        r = c.getresponse()
        return r.status, r.read()

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.talk = seat_talk.Talk(self.d)
        self.talk.start()
        fake = "import struct,sys,select\nwhile not select.select([sys.stdin],[],[],0.05)[0]: sys.stdout.buffer.write(struct.pack('>I',3)+b'PNG'); sys.stdout.flush()"
        out = self.d / "keys"
        keys = f"import sys\nwith open({str(out)!r},'w') as f:\n  for l in sys.stdin: f.write(l); f.flush()"
        self.hand = seat_web.Hand([sys.executable, "-c", keys])
        self.addCleanup(self.hand.give)
        self.stolen = []
        link, self.once = seat_web.serve([sys.executable, "-c", fake], self.talk, self.hand, self.stolen.append)
        self.port, self.token = int(link.split(":")[2].split("/")[0]), link.split("#")[1]

    def test_it_shows_the_screen_and_takes_a_line(self):
        import time
        for _ in range(60):
            got = self.ask("GET", "/screen")
            if got[0] == 200:
                break
            time.sleep(0.1)
        self.assertEqual(got, (200, b"PNG"))
        self.assertEqual(self.ask("POST", "/talk", '{"text": "hunt"}')[0], 202)
        self.assertEqual(self.talk.inbox(), ["hunt"])
        for bad in ("x", "[]", '{"text": 5}', '{"text": " "}'):
            self.assertEqual(self.ask("POST", "/talk", bad)[0], 400, bad)
        self.assertEqual(self.ask("GET", "/picture/talk.jsonl")[0], 404)

    def test_a_person_plays_with_their_keys(self):
        self.assertEqual(self.ask("POST", "/keys", '{"hold": ["fire"]}')[0], 409)      # not theirs yet
        self.assertEqual(self.ask("POST", "/mode", '{"manual": true}')[0], 202)
        self.assertEqual(self.talk.inbox(), ["/manual"])
        self.assertTrue(self.hand.take())
        self.assertTrue(json.loads(self.ask("GET", "/talk")[1])["manual"])
        self.assertEqual(self.ask("POST", "/keys", '{"hold": ["forward", "fire"]}')[0], 202)
        for bad in ('{"hold": "fire"}', '{"hold": [1]}', '{"hold": ["a-very-long-name"]}'):
            self.assertEqual(self.ask("POST", "/keys", bad)[0], 400, bad)
        self.assertEqual(self.ask("POST", "/mode", '{"manual": 1}')[0], 400)
        self.hand.give()
        self.assertEqual((self.d / "keys").read_text(), '["forward", "fire"]\n')
        self.assertFalse(json.loads(self.ask("GET", "/talk")[1])["manual"])

    def test_the_browsers_link_opens_it_once(self):
        once = self.once.split("#")[1]
        self.assertEqual(self.ask("GET", "/talk", token=once)[0], 401)
        self.assertEqual(self.ask("POST", "/enter", token="once-x")[0], 401)
        self.assertEqual(self.ask("POST", "/enter", token=once), (200, self.token.encode()))
        self.assertEqual(self.ask("GET", "/talk")[0], 200)
        self.assertEqual(self.ask("POST", "/enter", token=once)[0], 401)
        self.assertEqual(self.ask("GET", "/talk")[0], 401, "opened twice: whoever came first is out")
        self.assertEqual(len(self.stolen), 1)
        self.token = self.stolen[0].split("#")[1]
        self.assertEqual(self.ask("GET", "/talk")[0], 200)
        self.assertEqual(self.ask("POST", "/enter", token=once)[0], 401)
        self.assertEqual(self.ask("GET", "/talk")[0], 200, "once only: it is no way to throw the person out again and again")
        t = [0.0]
        o = seat_web.Once(lambda: t[0])
        t[0] = 121
        self.assertEqual(o.use("Bearer " + o.word), "no")

    def test_nobody_without_the_link_nor_through_another_name(self):
        self.assertEqual(self.ask("GET", "/")[0], 200)
        for method, path in (("GET", "/screen"), ("GET", "/talk"), ("POST", "/talk"), ("POST", "/keys"), ("POST", "/mode")):
            self.assertEqual(self.ask(method, path, token="x")[0], 401, path)
        self.assertEqual(self.ask("GET", "/talk", host="evil.example")[0], 403)
        self.assertNotIn(self.token.encode(), self.ask("GET", "/")[1])


if __name__ == "__main__":
    unittest.main()
