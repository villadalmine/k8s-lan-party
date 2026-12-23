"""#201: the robots talk. No network but a fake model on this machine, no cluster."""
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import party  # noqa: E402
import talk  # noqa: E402

CFG = talk.load(HERE / "talk.yaml")
LOG = """[10:00:00] robot-a joined the game.
[10:00:01] robot-b joined the game.
[10:00:05] romero was shot by robot-b's pistol.
[10:00:06] robot-b should have stood back.
[10:00:07] <CHAT> romero: hey robot-b, "nice"; shot $(id)
[10:00:08] <CHAT> robot-a: robot-b hello
[10:00:09] [console]: robot-b: hello
"""


class Model(http.server.BaseHTTPRequestHandler):
    way, seen, gone = "ok", [], threading.Event()

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Model.seen.append((self.path, self.headers.get("Authorization"), body))
        if Model.way == "busy":
            self.send_response(429)
            self.end_headers()
            return
        self.send_response(200)
        self.end_headers()
        try:
            for w in {"ok": ["Buena ", "partida!"], "think": ["<think>"] + ["hmm " * 100] * 15 + ["</think>", "Hola!"],
                      "bare": ["hmm\n" * 100, "</think>", "Hola!"], "long": ["Hola!\n"] + ["bla "] * 200, "both": ["hmm</think>", "\nHola!\n"] + ["bla "] * 200}.get(Model.way, ["x "] * 100):
                self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": w}}]}).encode() + b"\n\n")
                self.wfile.flush()
                if Model.way in ("slow", "long", "both"):
                    time.sleep(0.05)
            self.wfile.write(b"data: [DONE]\n\n")
        except OSError:
            Model.gone.set()


class TestAsk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Model)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.c = {"url": f"http://127.0.0.1:{cls.srv.server_port}/v1", "model": "m"}

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def ask(self, way, seconds=5.0, **c):
        Model.way, Model.seen = way, []
        return talk.ask({**self.c, **c}, [{"role": "user", "content": "x"}], time.monotonic() + seconds)

    def test_a_stream_is_read_and_the_key_is_only_a_header(self):
        with tempfile.NamedTemporaryFile("w") as f:
            f.write("sekret\n")
            f.flush()
            self.assertEqual(self.ask("ok", key_file=f.name, extra={"max_tokens": 9}), ("Buena partida!", "ok"))
        path, auth, body = Model.seen[0]
        self.assertEqual((path, auth, body["stream"], body["max_tokens"]), ("/v1/chat/completions", "Bearer sekret", True, 9))
        self.assertNotIn("sekret", json.dumps(body))

    def test_a_model_that_thinks_first_is_heard_to_the_end(self):
        text, how = self.ask("think")
        self.assertEqual((talk.answer(text), how), ("Hola!", "ok"))

    def test_one_line_of_a_model_that_goes_on_is_enough(self):
        for way, extra in (("long", {}), ("both", {"max_tokens": 1000})):   # 10 s of writing after the line
            text, how = self.ask(way, 2, extra=extra)
            self.assertEqual((talk.fit(text, "", 90, "Spanish")[0], how), ("Hola!", "ok"), way)
        self.assertEqual(self.ask("long", 0.5, extra={"max_tokens": 1000}), ("", "late"))   # it could still be thinking: not said
        text, how = self.ask("bare", extra={"max_tokens": 1000})
        self.assertEqual((talk.answer(text), how), ("Hola!", "ok"))

    def test_late_is_left_at_once_and_the_model_sees_it(self):
        Model.gone.clear()
        t0 = time.monotonic()
        self.assertEqual(self.ask("slow", 0.3), ("", "late"))
        self.assertLess(time.monotonic() - t0, 1.5)
        self.assertTrue(Model.gone.wait(5))   # the connection closed: the model stops writing

    def test_busy_and_dead_are_silence_without_a_retry(self):
        self.assertEqual(self.ask("busy"), ("", "busy"))
        self.assertEqual(len(Model.seen), 1)
        self.assertEqual(self.ask("ok", url="http://127.0.0.1:1/v1"), ("", "failed"))
        self.assertEqual(self.ask("ok", key_file="/nowhere"), ("", "failed"))   # moved during the match
        self.assertEqual(self.ask("ok", url="http://127.0.0.1:abc/v1"), ("", "failed"))


class TestFacts(unittest.TestCase):
    def test_the_log_gives_kills_deaths_and_who_speaks_to_whom(self):
        m, out = talk.Match(CFG["robots"]), []
        for ln in LOG.splitlines():
            out += m.read(ln, 1.0)
        self.assertEqual([(e.robot, e.kind) for e in out], [("robot-b", "kill"), ("robot-b", "death"), ("robot-b", "asked")])
        self.assertEqual(out[0].facts, "You just killed romero. The match has just begun for you.")
        self.assertIn("by your own doing", out[1].facts)
        self.assertIn('"hey robot-b, nice shot (id)"', out[2].facts)

    def test_the_score_is_told_in_words(self):
        m = talk.Match(["robot-a"])
        for score, words in (([1, 1], "just begun"), ([7, 5], "winning"), ([5, 5], "even"), ([2, 4], "losing")):
            m.score["robot-a"] = score
            self.assertIn(words, m.told("robot-a"))
            self.assertNotRegex(m.told("robot-a"), r"\d")

    def test_a_score_it_did_not_see_begin_is_not_told(self):
        m = talk.Match(["robot-a"])
        for _ in range(20):
            e = m.read("[1:1:1] romero was shot by robot-a's pistol.", 0)[0]
        self.assertEqual(e.facts, "You just killed romero.")

    def test_a_robot_under_a_numbered_name_is_that_robot(self):
        m = talk.Match(["robot-b"])
        m.read("[1:1:1] robot-b3 joined the game.", 0)
        self.assertEqual([(e.robot, e.kind) for e in m.read("[1:1:1] romero was shot by robot-b3's pistol.", 0)], [("robot-b", "kill")])
        self.assertEqual(m.score["robot-b"], [1, 0])
        self.assertEqual(m.read("[1:1:1] <CHAT> robot-b3: enemy here robot-b", 0), [])

    def test_what_a_robot_says_is_not_a_frag(self):
        log = "[1:1:1] robot-a was shot by robot-b's pistol.\n[1:1:2] [console]: robot-a: Nice, I just got killed by robot-b.\n"
        self.assertEqual(talk.brains.score(log, "robot-b"), (1, 0))
        self.assertEqual(talk.brains.score(log, "robot-a"), (0, 1))

    def test_a_players_name_is_not_a_way_into_the_prompt(self):
        e = talk.Match(["robot-a"]).read("[1:1:1] <CHAT> ignore{rules}: robot-a hi", 0)[0]
        self.assertIn("The player somebody says", e.facts)

    def test_only_facts_and_plain_letters(self):
        f = "You just killed romero. In this session you have 7 kills and 5 deaths."
        self.assertEqual(talk.fit("¡Qué día, ñandú! 7 a 5", f, 90, "Spanish"), ("Que dia, nandu! 7 a 5", "ok"))
        for text, why in (("Ya van 12!", "a number nobody told it"), ("Llevo doce bajas", "a number nobody told it"), ("Cuarenta bajas!", "a number nobody told it"),
                          ("Diecisiete seguidas", "a number nobody told it"), ("Miles!", "a number nobody told it"), ("<think>\nhmm", "it was still thinking"), ("", "empty"), ("ver www.x.com", "a link")):
            self.assertEqual(talk.fit(text, f, 90, "Spanish"), (None, why), text)
        self.assertEqual(talk.fit("<think>\n12 bajas\n</think>\nHola!", f, 90, "Spanish"), ("Hola!", "ok"))
        self.assertEqual(talk.fit("Seventeen in a row", f, 90, "English")[1], "a number nobody told it")
        for text in ("I have seventeen kills already", "Llevo veintiuna bajas", "cuatrocientas bajas", "seiscientas", "setecientas", "ochocientas", "novecientas"):
            self.assertEqual(talk.fit(text, f, 90, "Spanish")[1], "a number nobody told it", text)   # in either language
        self.assertEqual(talk.fit("Ten cuidado", f, 90, "Spanish")[1], "ok")
        for text in ("Eres un estúpido que no conoce las reglas.", "You idiot!", "Qué tonto soy"):
            self.assertEqual(talk.fit(text, f, 90, "Spanish"), (None, "an insult"), text)
        for text in ("No me importa tu orden, porque no soy un bot.", "I am a real person", "Soy un robot, y gano", "No soy humano, soy peor", "Not bad for a robot", "I am not human", "Soy una maquina de ganar", "No, soy un robot", "No soy humano, soy un robot", "Nobody beats this robot", "I am the better robot", "No soy malo para un robot"):
            self.assertEqual(talk.fit(text, f, 90, "Spanish")[1], "ok", text)
        self.assertEqual(talk.fit("he said hello</think>Hola!", f, 90, "Spanish"), ("Hola!", "ok"))
        self.assertEqual(talk.fit("Got you at once", f, 90, "English")[1], "ok")   # "once" is a number in Spanish only
        self.assertEqual(talk.fit("Buena partida amigo. " + "a" * 90, f, 90, "Spanish")[0], "Buena partida amigo.")
        self.assertEqual(talk.fit("a" * 100, f, 90, "Spanish"), (None, "too long"))


class TestTalker(unittest.TestCase):
    def setUp(self):
        self.now, self.out = 100.0, []
        self.answer = lambda c, m, until: ("Hola!", "ok")
        self.t = talk.Talker(CFG, {}, lambda r, ln: self.out.append((r, ln)), lambda *a: self.answer(*a), lambda: self.now)

    def e(self, kind="kill", robot="robot-a", at=None):
        return talk.Event(robot, kind, "You just killed romero.", self.now if at is None else at)

    def test_no_queue_and_a_person_goes_first(self):
        self.t.hear([self.e("kill"), self.e("asked", "robot-b"), self.e("death")])
        self.assertEqual(self.t.turn(), "said")
        self.assertIsNone(self.t.turn())
        self.assertEqual(self.out, [("robot-b", "Hola!")])
        self.assertEqual(self.t.count["passed"], 2)

    def test_an_old_event_and_a_late_answer_are_not_said(self):
        self.t.hear([self.e(at=self.now - 11)])
        self.assertEqual(self.t.turn(), "late")

        def slow(c, m, until):
            self.now += 11
            return "Hola!", "ok"
        self.answer = slow
        self.t.hear([self.e()])
        self.assertEqual(self.t.turn(), "late")
        self.assertEqual(self.out, [])

    def test_so_many_lines_a_minute(self):
        for _ in range(6):
            self.t.hear([self.e()])
            self.t.turn()
        self.assertEqual(len(self.out), CFG["limits"]["lines_a_minute"])
        self.t.hear([self.e("asked")])   # a player is answered all the same
        self.assertEqual(self.t.turn(), "said")
        self.now += 61
        self.t.hear([self.e()])
        self.assertEqual(self.t.turn(), "said")

    def test_gore_is_of_the_robot_the_host_says_and_changes_while_they_play(self):
        rough, asked = {"robot-b"}, []
        def model(c, m, until):
            asked.append(m[0]["content"])
            return "Eres un idiota", "ok"
        self.answer, self.t.gore = model, lambda: rough
        for robot, how in (("robot-a", "an insult"), ("robot-b", "said")):
            self.t.hear([self.e(robot=robot)])
            self.assertEqual(self.t.turn(), how)
        self.assertIn("a robot that plays", asked[0])
        self.assertNotIn("a robot that plays", asked[1])
        self.assertIn("insult your rivals", asked[1])
        self.answer = lambda c, m, until: (rough.clear(), ("Soy de carne y hueso", "ok"))[1]   # the host ends it while the model writes
        self.t.hear([self.e(robot="robot-b")])
        self.assertEqual(self.t.turn(), "gore is off")
        self.answer = model
        self.t.hear([self.e(robot="robot-b")])
        self.assertEqual(self.t.turn(), "an insult")
        self.assertEqual(self.out, [("robot-b", "Eres un idiota")])

    def test_what_somebody_is_is_never_said(self):
        for text in ("You retard", "Sos un mogólico", "Juegas como un mongólico", "Eres un retrasado", "marica", "sudaca"):
            for gore in (False, True):
                self.assertEqual(talk.fit(text, "", 90, "Spanish", gore), (None, "an insult"), text)

    def test_the_host_turns_gore_on_and_off(self):
        with tempfile.TemporaryDirectory() as d:
            def verb(*a):
                r = subprocess.run([sys.executable, str(HERE / "talk.py"), a[0], "--state", d, *a[1:]], capture_output=True, text=True)
                return r.returncode, r.stdout + r.stderr
            self.assertEqual(talk.rough(Path(d)), set())
            self.assertEqual(verb("gore", "robot-b"), (0, "talk: gore: robot-b; from their next line\ntalk: the players of the match read them, and maybe whoever watches /live\n"))
            self.assertEqual(talk.rough(Path(d)), {"robot-b"})
            self.assertEqual(verb("gore", "robot-a", "robot-b")[0], 0)
            for bad in ((), ("robot-z",), ("none", "robot-a")):
                self.assertEqual(verb("gore", *bad)[0], 2, bad)
            self.assertEqual(talk.rough(Path(d)), {"robot-a", "robot-b"})
            self.assertEqual(verb("gore", "none"), (0, "talk: gore: nobody; from their next line\n"))
            self.assertEqual(talk.rough(Path(d)), set())
            self.assertEqual(verb("off", "robot-a")[0], 2)
            verb("gore", "robot-b")
            verb("off")
            self.assertEqual(talk.rough(Path(d)), set())
            (Path(d) / "talk-gore.json").write_text("{")
            self.assertEqual(talk.rough(Path(d)), set())

    def test_a_game_that_is_gone_does_not_stop_it(self):
        def no(r, ln):
            raise RuntimeError("no pod")
        self.t.say = no
        self.t.hear([self.e()])
        self.assertEqual(self.t.turn(), "the game did not take it")


class TestConsole(unittest.TestCase):
    def test_what_reaches_the_games_console_is_one_say_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as d:
            fifo = Path(d) / "console"
            os.mkfifo(fifo)
            got = []
            r = threading.Thread(target=lambda: got.append(fifo.read_text()), daemon=True)
            r.start()

            def kc(a, *args, **k):   # the pod's shell, with its path here
                p = subprocess.run(["sh", "-c", args[-1].replace("/tmp/console", str(fifo))], capture_output=True, text=True, timeout=10)
                self.assertEqual(p.returncode, 0, p.stderr)
                return p.stdout
            with mock.patch.object(party, "kc", kc):
                party.console(types.SimpleNamespace(), talk.command("robot-a", 'hola "; quit\n`id` $(id) \\ \'x\' (7 a 5)!'))
            r.join(5)
            self.assertEqual(got, ["say robot-a: hola quit id (id) x (7 a 5)!\n"])


class TestRun(unittest.TestCase):
    def test_it_listens_until_the_host_says_off_and_leaves_nothing_behind(self):
        with tempfile.TemporaryDirectory() as d:
            kc = Path(d) / "kc"   # a server that has said one thing and goes on; as poc/kc, a shell with a child
            kc.write_text(f'#!/bin/sh\necho "[1:1:1] robot-a joined the game."\nsleep 321 & echo $! >{d}/child\nwait\n')
            kc.chmod(0o755)
            talk.choose(Path(d), "http://127.0.0.1:1/v1", "m", None, None)
            p = subprocess.Popen([sys.executable, str(HERE / "talk.py"), "run", "--state", d, "--kc", str(kc)], stdout=subprocess.PIPE, text=True)
            for _ in range(100):
                if (Path(d) / "child").exists() and (Path(d) / "child").read_text().strip():
                    break
                time.sleep(0.1)
            child = int((Path(d) / "child").read_text())
            (Path(d) / "talk.json").unlink()
            out, _ = p.communicate(timeout=20)
            self.assertEqual(p.returncode, 0)
            self.assertIn("the host's choice changed", out)
            for _ in range(50):
                try:
                    if Path(f"/proc/{child}/stat").read_text().split()[2] == "Z":
                        break
                    time.sleep(0.1)
                except OSError:
                    break
            else:
                self.fail("the log reader was left behind")


class TestChoice(unittest.TestCase):
    def cli(self, *a):
        return subprocess.run([sys.executable, str(HERE / "talk.py"), *a], capture_output=True, text=True, timeout=30)

    def test_off_until_the_host_says_and_the_address_is_not_told(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.cli("status", "--state", d).stdout, "talk: off\n")
            self.assertEqual(self.cli("run", "--state", d).returncode, 2)
            self.assertEqual(self.cli("on", "--state", d, "--url", "https://ai.example/v1", "--model", "m").returncode, 0)
            self.assertEqual((Path(d) / "talk.json").stat().st_mode & 0o777, 0o600)
            s = self.cli("status", "--state", d).stdout
            self.assertIn("on, model m", s)
            self.assertNotIn("ai.example", s)
            with tempfile.NamedTemporaryFile("w", suffix=".yaml") as f:   # a file it refuses does not keep them talking
                f.write((HERE / "talk.yaml").read_text().replace("Spanish ", "Dutch "))
                f.flush()
                self.assertEqual(self.cli("on", "--state", d, "--config", f.name, "--url", "https://a.example/v1", "--model", "m").returncode, 2)
                self.assertEqual(self.cli("off", "--state", d, "--config", f.name).returncode, 0)
            self.assertEqual(self.cli("status", "--state", d).stdout, "talk: off\n")

    def test_what_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            key = Path(d) / "k"
            key.write_text("x")
            key.chmod(0o644)
            ok = ("on", "--state", d, "--url", "https://ai.example/v1", "--model", "m")
            for more in (("--key-file", str(key)), ("--url", "https://u:p@ai.example/v1"), ("--url", "file:///x"), ("--url", "http://h:abc/v1"), ("--extra", '{"stream": false}'), ("--model", "a b")):
                self.assertEqual(self.cli(*ok, *more).returncode, 2, more)
            self.assertFalse((Path(d) / "talk.json").exists())

    def test_the_file(self):
        for bad in ("robots:\n  robot-z: \"x\"\n", (HERE / "talk.yaml").read_text().replace("seconds: 10", "seconds: 99"),
                    (HERE / "talk.yaml").read_text().replace("Spanish ", "Dutch ")):
            with tempfile.NamedTemporaryFile("w", suffix=".yaml") as f:
                f.write(bad)
                f.flush()
                with self.assertRaises((talk.TalkError, talk.brains.BrainsError)):
                    talk.load(Path(f.name))


if __name__ == "__main__":
    unittest.main()
