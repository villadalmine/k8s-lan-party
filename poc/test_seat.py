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
import seat_mcp  # noqa: E402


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
        self.s = seat.Seat(self.g, str(self.d / "order"), str(self.d / "seat.json"), clock=lambda: self.t[0])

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


class Mcp(unittest.TestCase):
    def setUp(self):
        self.ran = []

        def run(argv, input=None, **kw):
            self.ran.append((argv, input))
            return types.SimpleNamespace(returncode=0, stdout='{"health": 100, "places": []}', stderr="")
        self.seat = seat_mcp.Seat(["pod"], run=run)
        seat_mcp.time = types.SimpleNamespace(sleep=lambda s: None)

    def ask(self, method, **params):
        return seat_mcp.answer(self.seat, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})

    def test_it_speaks_mcp(self):
        self.assertEqual(self.ask("initialize", protocolVersion="2025-06-18")["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(self.ask("initialize", protocolVersion="1999-01-01")["result"]["protocolVersion"], seat_mcp.VERSIONS[0])
        self.assertEqual([t["name"] for t in self.ask("tools/list")["result"]["tools"]], ["look", "order"])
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

    def test_the_two_sides_have_the_same_orders(self):
        self.assertEqual(seat_mcp.DO, seat.DO)

    def test_a_broken_line_is_answered_and_the_next_one_too(self):
        r = subprocess.run([sys.executable, str(HERE / "seat_mcp.py"), "--exec", "false"], input='x\n{"jsonrpc":"2.0","id":7,"method":"ping"}\n',
                           capture_output=True, text=True, timeout=20)
        self.assertEqual([json.loads(x).get("id") for x in r.stdout.splitlines()], [None, 7])


if __name__ == "__main__":
    unittest.main()
