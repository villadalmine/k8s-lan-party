#!/usr/bin/env python3
"""poc/doom/plan.py, the strategist (#138), against a fake model on 127.0.0.1: only an order of the list is written, and nothing it answers can break the robot."""
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "doom"))
import plan  # noqa: E402

SEEN = {"health": 80, "armour": 0, "ammo": 12, "weapon": "pistol", "dead": False, "person_plays": False, "foe_in_sight": False, "foe_last_seen_s": 4.0,
        "last_order": {"do": "go", "to": "medikit-1", "ended": "reached"}, "here": [1, 2],
        "events": [{"ago": 1, "what": "a line somebody wrote"}],
        "places": [{"id": "shotgun-1", "walk": 300, "side": "left"}, {"id": "medikit-1", "walk": 350, "side": "left", "taken_s": 5}]}


class Model(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        s = self.server
        s.asked.append((self.headers["Authorization"], json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        time.sleep(s.slow)
        out = s.raw if s.raw is not None else json.dumps({"choices": [{"message": {"content": s.says}}], "usage": {"prompt_tokens": 200, "completion_tokens": 20}}).encode()
        self.send_response(s.code)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        try:
            self.wfile.write(out)
        except OSError:
            pass

    def log_message(self, *a):
        pass


class Plan(unittest.TestCase):
    def setUp(self):
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Model)
        self.srv.asked, self.srv.says, self.srv.code, self.srv.slow, self.srv.raw = [], '{"do": "go", "to": "shotgun-1", "seconds": 12}', 200, 0, None
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.d = Path(tempfile.mkdtemp())
        self.url = f"http://127.0.0.1:{self.srv.server_port}/v1"
        self.t = 100.0
        self.p = plan.Planner(self.url, "vk-robot", "plan", 6, str(self.d / "seat.json"), str(self.d / "order"), clock=lambda: self.t)
        self.see()

    def see(self, **other):
        (self.d / "seat.json").write_text(json.dumps({**SEEN, "at": time.time(), **other}))

    def test_an_order_reaches_the_robot(self):
        self.assertEqual(self.p.step(), "ordered")
        self.assertEqual(json.loads((self.d / "order").read_text()), {"do": "go", "to": "shotgun-1", "seconds": 12.0})
        key, asked = self.srv.asked[0]
        self.assertEqual((key, asked["model"]), ("Bearer vk-robot", "plan"))
        text = asked["messages"][1]["content"]
        self.assertIn("health 80, armour 0, weapon pistol, ammo 12.", text)
        self.assertIn("go medikit-1, ended: reached", text)
        self.assertIn("shotgun-1 300", text)
        self.assertNotIn("medikit-1 350", text, "what somebody just took is no place to go")
        self.assertNotIn("somebody wrote", text)
        self.assertIsNone(self.p.step(), "not before its time")
        self.t += 6
        self.assertEqual(self.p.step(), "ordered")
        self.assertIn("asked 2, ordered 2", self.p.told())
        self.assertIn("400 tokens in and 40 out", self.p.told())

    def test_nothing_but_an_order_of_the_list_is_written(self):
        for says in ("go to the shotgun", '{"do": "go", "to": "medikit-9", "seconds": 5}', '{"do": "quit"}', '{"do": "hunt", "seconds": 900}',
                     '{"do": "hunt", "seconds": 5, "run": "rm -rf /"}', '{"do": "go", "to": {"a": 1}}', "", None, '["hunt"]'):
            self.srv.says = says
            self.t += 6
            self.assertEqual(self.p.step(), "bad", says)
        for raw in (b"not json", b"[]", b'{"choices": []}', b'{"choices": [{"message": null}]}', b'{"choices": [{"message": {"content": "{}"}}], "usage": 3}'):
            self.srv.raw = raw
            self.t += 6
            self.assertEqual(self.p.step(), "bad", raw)
        self.assertFalse((self.d / "order").exists())
        self.srv.raw, self.srv.says = None, 'Sure:\n```json\n{"do": "hunt", "seconds": 5}\n```'
        self.t += 6
        self.assertEqual(self.p.step(), "ordered", "a code block around it is no reason to lose it")

    def test_a_late_answer_is_dropped(self):
        self.srv.slow = 0.5
        keep, plan.LATE = plan.LATE, 0.2
        try:
            self.assertEqual(self.p.step(), "late")
        finally:
            plan.LATE = keep
        self.srv.slow, self.t = 0.3, self.t + 6
        threading.Timer(0.1, lambda: self.see(dead=True)).start()
        self.assertEqual(self.p.step(), "late", "the player died while the model thought")
        self.assertFalse((self.d / "order").exists())

    def test_a_refusal_is_not_asked_again_at_once(self):
        self.srv.code = 429
        self.assertEqual(self.p.step(), "refused")
        self.t += 6
        self.assertIsNone(self.p.step())
        self.t += plan.REST
        self.srv.code = 200
        self.see()
        self.assertEqual(self.p.step(), "ordered")
        self.p.url = "http://127.0.0.1:9/v1"
        self.t += 6
        self.assertEqual(self.p.step(), "refused")
        self.assertIn("no gateway answered", self.p.told())

    def test_nothing_is_asked_when_there_is_nobody_to_command(self):
        for other in ({"dead": True}, {"person_plays": True}, {"here": None}, {"at": time.time() - 60}):
            self.see(**other)
            self.assertIsNone(self.p.step(), other)
        (self.d / "seat.json").unlink()
        self.assertIsNone(self.p.step())
        self.assertEqual(self.srv.asked, [])

    def test_without_a_key_it_says_so_and_with_a_term_it_tells_what_it_did(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("LLM_")}
        r = subprocess.run([sys.executable, str(HERE / "doom/plan.py")], env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0)
        self.assertIn("plans: none", r.stdout)
        p = subprocess.Popen([sys.executable, str(HERE / "doom/plan.py")], env={**env, "LLM_URL": self.url, "LLM_KEY": "vk-robot"}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        time.sleep(1.5)
        p.terminate()
        out = p.communicate(timeout=20)[0]
        self.assertTrue(out.startswith("plans: asked "), out)
        self.assertNotIn("vk-robot", out)


class Robot(unittest.TestCase):
    def pod(self, brain: str) -> str:
        return subprocess.run([str(HERE / "doom/pod.sh"), "bot", "img", "b", brain], capture_output=True, text=True, check=True).stdout

    def test_only_a_strategists_pod_reaches_the_gateway_with_its_own_key(self):
        y = self.pod("strategist")
        self.assertIn('edge-mesh/llm: "yes"', y)
        self.assertEqual(y.count("name: llm-robot-b, "), 2)
        self.assertEqual(y.count("optional: true"), 2, "without a key it plays all the same")
        for other in ("tactical", "detector:easy"):
            self.assertNotIn("llm", self.pod(other))


if __name__ == "__main__":
    unittest.main()
