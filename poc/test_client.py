#!/usr/bin/env python3
"""poc/doom/client.sh, how a robot gets into the game, with fakes for the X server, the game and the keyboard."""
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "doom"))
import joined  # noqa: E402


class Client(unittest.TestCase):
    def play(self, heard_at: int, says: str, name: str = "robot-a", given: str = "robot-a", gone: bool = False) -> tuple[int, str, int]:
        """Runs a session of a second in which the game hears only the `heard_at`-th press of F8: exit code, output, presses."""
        d = Path(tempfile.mkdtemp())
        (d / "bin").mkdir()
        (d / "odamex").mkdir()
        log = d / ".odamex/odamex.log"
        log.parent.mkdir()
        fakes = {
            "bin/Xvfb": "exec /bin/sleep 60",
            "bin/sleep": "exec /bin/sleep 0.02",
            "odamex/odamex": f"printf '%s\\n' 'Requesting server state' 'MAP15: x' 'robot-b has connected.' '{given} has connected.' 'Welcome to Odamex' 'robot-b joined the game.' >{log}; " + ("trap '' TERM; while :; do /bin/sleep 1; done" if gone else "exec /bin/sleep 60"),   # a game may ignore TERM
            "bin/xdotool": f'[ "$1 $2" = "keydown F8" ] || exit 0\n'
                           f"echo x >>{d}/presses; [ $(wc -l <{d}/presses) -ne {heard_at} ] || echo '{says}' >>{log}",
            "bin/python3": "exec /bin/sleep 90" if gone else "echo brain: played \"$@\" key \"${LLM_KEY:-none}\"",
            "bin/joined.py": ('[ "$1" != --gone ] || { : >"$2"; exit 0; }\n' if gone else "") + f"exec {sys.executable} {HERE / 'doom/joined.py'} \"$@\"",
        }
        for path, body in fakes.items():
            (d / path).write_text("#!/bin/bash\n" + body + "\n")
            (d / path).chmod(0o755)
        script = (HERE / "doom/client.sh").read_text().replace("/tmp/", f"{d}/").replace("/opt/odamex", str(d / "odamex"))
        r = subprocess.run(["bash", "-c", script, "client.sh", "127.0.0.1", "10666", "1", name], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "PATH": f"{d}/bin:{os.environ['PATH']}", "OUT": str(d / "out")})
        self.assertIn(f"client {name}: connecting", r.stdout)
        presses = d / "presses"
        return r.returncode, r.stdout, len(presses.read_text().splitlines()) if presses.exists() else 0

    def test_a_lost_key_is_pressed_again_until_the_server_says_it_joined(self):
        code, out, presses = self.play(3, "robot-a joined the game.")
        self.assertEqual((code, presses), (0, 3), out)
        self.assertIn("in the game, playing", out)

    def test_the_servers_number_after_the_name_counts_and_another_player_does_not(self):
        self.assertEqual(self.play(1, "robot-a2 joined the game on the BLUE team.", given="robot-a2")[::2], (0, 1))
        for other in ("robot-b", "robot-a2"):
            code, out, _ = self.play(1, f"{other} joined the game.")
            self.assertEqual(code, 3, other)
            self.assertNotIn("in the game, playing", out, "watching is never called playing")

    def test_a_strategist_is_the_tactical_brain_with_a_seat_and_a_planner_that_alone_has_the_key(self):
        with unittest.mock.patch.dict(os.environ, {"BRAIN": "strategist", "LLM_KEY": "vk-robot"}):
            out = self.play(1, "robot-a joined the game.")[1]
        brain, planner = [l for l in out.splitlines() if "brain: played" in l]
        self.assertIn("--profile tactical", brain)
        self.assertIn("--seat", brain)
        self.assertNotIn("vk-robot", brain)
        self.assertIn("plan.py key vk-robot", planner)
        self.assertNotIn("plan.py", self.play(1, "robot-a joined the game.")[1])

    def test_a_long_name_is_the_one_the_server_gave(self):
        """As Odamex 12.3.0 says them: 15 characters, and the number eats into the name."""
        for name, given in (("alexander-the-great", "alexander-the-g"), ("abcdefghijklmno", "abcdefghijklmn2")):
            self.assertEqual(self.play(2, f"{given} joined the game.", name, given)[::2], (0, 2), given)
            self.assertIn(f"--name {given} --team", self.play(1, f"{given} joined the game.", name, given)[1], "the brain gets the name its calls are said under")

    def test_its_own_join_is_never_another_players(self):
        def log(connected, *after):
            return "\n".join([f"{x} has connected." for x in connected] + ["Welcome to Odamex", *after]) + "\n"
        yes = [("robot-a", ["robot-b", "robot-a"], "robot-a joined the game."), ("ana", ["ana2", "ana"], "ana joined the game."),
               ("ana", ["ana", "ana2"], "ana2 joined the game."), ("ana", ["ana2"], "ana2 joined the game on the RED team."),
               ("ana2", ["ana22"], "ana22 joined the game."), ("alexander-the-great", ["alexander-the-g"], "alexander-the-g joined the game."),
               ("abcdefghijklmno", ["abcdefghijklmn2"], "abcdefghijklmn2 joined the game.")]
        no = [("robot-a", ["robot-b", "robot-a"], "robot-b joined the game."), ("robot-a", ["robot-b"], "robot-b joined the game."),
              ("ana", ["ana2", "ana"], "ana2 joined the game."), ("ana", ["ana"], "ana2 joined the game."),
              ("ana", ["ana"], "<CHAT> x: ana joined the game."), ("ana", ["ana"], "ana2 has connected."), ("ana", [], "ana joined the game.")]
        no.append(("ana", ["ana", "ana2"], "ana joined the game."))   # the server called it ana2: the other ana joined
        self.assertFalse(joined.joined("MAP15: x\nana2 has connected.\nana2 joined the game.\n", "ana"), "not welcomed yet: another player's lines")
        for want, cases in ((True, yes), (False, no)):
            for name, connected, line in cases:
                self.assertEqual(joined.joined(log(connected, line), name), connected[-1] if want else "", (name, connected, line))

    def test_a_players_stream_does_not_wait_for_the_join_nor_a_failed_press_end_it(self):
        text = (HERE / "doom/play-client.sh").read_text()
        self.assertLess(text.index("until joined.py"), text.index("watch_stream.py & STREAM"))
        self.assertRegex(text, r'joined the game" \) & JOIN=')
        self.assertIn("key F8 || true", text)

    def test_the_servers_welcome_is_the_one_joined_py_looks_for(self):
        self.assertIn(f'+sv_motd "{joined.WELCOME}"', (HERE / "doom/server.sh").read_text())

    def test_the_image_has_it_and_its_hash_counts_it(self):
        for f in ("Containerfile", "build.sh"):
            self.assertEqual((HERE / "doom" / f).read_text().count("joined.py"), 2, f)

    def test_a_client_that_a_new_server_does_not_have_is_out_and_silence_says_nothing(self):
        import socket
        import threading
        # as Odamex 12.3.0 answers: the number of clients, the map, the file, then the names, each ended by a zero
        answers = [b"", b"\x01\x08MAP15\0robot-a\0", b"\0\x08MAP15\0", b"\0\x08MAP15\0", b"\x01\x08MAP15\0robot-a\0"] + [b"\x01\x08MAP15\0big-robot-a\0"] * 3
        asked = []
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s, tempfile.TemporaryDirectory() as d:
            s.bind(("127.0.0.1", 0))

            def serve():
                for a in answers:
                    q, who = s.recvfrom(64)
                    asked.append(q)
                    s.sendto(a, who)
            threading.Thread(target=serve, daemon=True).start()
            log = Path(d) / "log"
            log.write_text("robot-a has connected.\nWelcome to Odamex\n")
            joined.wait_gone("127.0.0.1", s.getsockname()[1], "robot-a", str(log), every=0.01)
        self.assertEqual(asked, [joined.QUERY] * len(answers), "three in a row without it, and not before")

    def test_every_client_asks_and_comes_back(self):
        for f, after in (("client.sh", "cleanup; exit 3"), ("watch-client.sh", "connecting again"), ("play-client.sh", "starting again")):
            text = (HERE / "doom" / f).read_text()
            self.assertEqual(text.count("joined.py --gone "), 1, f)
            self.assertIn(after, text[text.index('/gone" ]; then' if f != "play-client.sh" else "/gone ]; then"):], f)

    def test_a_session_ends_when_the_server_does_not_have_it(self):
        code, out, _ = self.play(1, "robot-a joined the game.", gone=True)
        self.assertEqual(code, 3, out)
        self.assertIn("does not have it in the game any more", out)
        self.assertNotIn("left the game after", out)


if __name__ == "__main__":
    unittest.main()
