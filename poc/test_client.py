#!/usr/bin/env python3
"""poc/doom/client.sh, how a robot gets into the game, with fakes for the X server, the game and the keyboard."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


class Client(unittest.TestCase):
    def play(self, heard_at: int, says: str) -> tuple[int, str, int]:
        """Runs a session of a second in which the game hears only the `heard_at`-th press of F8: exit code, output, presses."""
        d = Path(tempfile.mkdtemp())
        (d / "bin").mkdir()
        (d / "odamex").mkdir()
        log = d / ".odamex/odamex.log"
        log.parent.mkdir()
        fakes = {
            "bin/Xvfb": "exec /bin/sleep 60",
            "bin/sleep": "exec /bin/sleep 0.02",
            "odamex/odamex": f"printf '%s\\n' 'Requesting server state' 'MAP15: x' 'robot-b joined the game.' >{log}; exec /bin/sleep 60",
            "bin/xdotool": f'[ "$1 $2" = "keydown F8" ] || exit 0\n'
                           f"echo x >>{d}/presses; [ $(wc -l <{d}/presses) -ne {heard_at} ] || echo '{says}' >>{log}",
            "bin/python3": "echo brain: played",
        }
        for name, body in fakes.items():
            (d / name).write_text("#!/bin/bash\n" + body + "\n")
            (d / name).chmod(0o755)
        script = (HERE / "doom/client.sh").read_text().replace("/tmp/", f"{d}/").replace("/opt/odamex", str(d / "odamex"))
        r = subprocess.run(["bash", "-c", script, "client.sh", "127.0.0.1", "10666", "1", "robot-a"], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "PATH": f"{d}/bin:{os.environ['PATH']}", "OUT": str(d / "out")})
        presses = d / "presses"
        return r.returncode, r.stdout, len(presses.read_text().splitlines()) if presses.exists() else 0

    def test_a_lost_key_is_pressed_again_until_the_server_says_it_joined(self):
        code, out, presses = self.play(3, "robot-a joined the game.")
        self.assertEqual((code, presses), (0, 3), out)
        self.assertIn("in the game, playing", out)

    def test_the_servers_number_after_the_name_counts_and_another_player_does_not(self):
        self.assertEqual(self.play(1, "robot-a2 joined the game on the BLUE team.")[::2], (0, 1))
        code, out, _ = self.play(1, "robot-b joined the game.")
        self.assertEqual(code, 3)
        self.assertNotIn("in the game, playing", out, "watching is never called playing")


if __name__ == "__main__":
    unittest.main()
