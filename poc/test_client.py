#!/usr/bin/env python3
"""poc/doom/client.sh, how a robot gets into the game, with fakes for the X server, the game and the keyboard."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "doom"))
import joined  # noqa: E402


class Client(unittest.TestCase):
    def play(self, heard_at: int, says: str, name: str = "robot-a", given: str = "robot-a") -> tuple[int, str, int]:
        """Runs a session of a second in which the game hears only the `heard_at`-th press of F8: exit code, output, presses."""
        d = Path(tempfile.mkdtemp())
        (d / "bin").mkdir()
        (d / "odamex").mkdir()
        log = d / ".odamex/odamex.log"
        log.parent.mkdir()
        fakes = {
            "bin/Xvfb": "exec /bin/sleep 60",
            "bin/sleep": "exec /bin/sleep 0.02",
            "odamex/odamex": f"printf '%s\\n' 'Requesting server state' 'MAP15: x' 'robot-b has connected.' '{given} has connected.' 'Welcome to Odamex' 'robot-b joined the game.' >{log}; exec /bin/sleep 60",
            "bin/xdotool": f'[ "$1 $2" = "keydown F8" ] || exit 0\n'
                           f"echo x >>{d}/presses; [ $(wc -l <{d}/presses) -ne {heard_at} ] || echo '{says}' >>{log}",
            "bin/python3": "echo brain: played \"$@\"",
            "bin/joined.py": f"exec {sys.executable} {HERE / 'doom/joined.py'} \"$@\"",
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


if __name__ == "__main__":
    unittest.main()
