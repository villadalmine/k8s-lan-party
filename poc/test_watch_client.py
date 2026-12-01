"""poc/doom/watch-client.sh, the spectator behind /live and the host's views (#120): it follows its player again when that player leaves
and joins the game again. The house's robots reconnect every 10 minutes, and a spectator that followed once stayed on a fixed spot for
days. The real script runs here with a fake Odamex, a fake Xvfb and a fake frame stream; no game, no display."""
from __future__ import annotations

import os
import subprocess
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parent / "doom" / "watch-client.sh"

# The fake game: it writes what Odamex writes to its log on connecting with +spy, counts its runs, and on its first run the followed
# player leaves and joins again (as robot-a does every 10 minutes).
FAKE_ODAMEX = textwrap.dedent("""\
    #!/bin/bash
    mkdir -p "$HOME/.odamex"; log="$HOME/.odamex/odamex.log"
    n=$(( $(cat "$HOME/runs" 2>/dev/null || echo 0) + 1 )); echo "$n" >"$HOME/runs"
    echo "args: $*" >>"$HOME/args"
    [ "$n" != "${FAIL_RUN:-0}" ] || exit 1   # this run never connects (the server still holds the old connection)
    { echo "Requesting server state"; echo "MAP01: the arena"; echo "watch-host has connected."; echo "Following player 'robot-a'. Use 'spy' with no player name to unfollow."; } >>"$log"
    if [ "$n" = 1 ]; then sleep 1; { echo "robot-a disconnected. (3 FRAGS, 7 DEATHS)"; echo "robot-a has connected."; echo "robot-a joined the game."; } >>"$log"; fi
    exec sleep 600
    """)


class WatchClientFollowsAgain(unittest.TestCase):
    def run_client(self, home: Path, seconds: float, **extra: str) -> tuple[str, int]:
        bin_ = home / "bin"
        bin_.mkdir()
        for name, body in (("odamex", FAKE_ODAMEX), ("Xvfb", "#!/bin/sh\nexec sleep 600\n"), ("stream.py", "import time\ntime.sleep(600)\n")):
            f = bin_ / name
            f.write_text(body)
            f.chmod(0o755)
        env = {"PATH": f"{bin_}:/usr/bin:/bin", "WATCH_HOME": str(home), "ODAMEX_DIR": str(bin_), "STREAM_PY": str(bin_ / "stream.py"),
               "WATCH_TOKEN": "a" * 64, "REJOIN_WAIT": "0", "RETRY_WAIT": "1", **extra}
        proc = subprocess.Popen(["bash", str(SCRIPT), "doom.house.svc.cluster.local", "10666", "robot-a", "host"], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline and proc.poll() is None:
            time.sleep(0.2)
        alive = proc.poll() is None
        if alive:
            os.killpg(proc.pid, 15)
        out = proc.communicate(timeout=10)[0]
        self.assertTrue(alive, "the spectator should keep running: " + out)
        runs = int((home / "runs").read_text())
        return out, runs

    def test_it_connects_again_when_its_player_joins_again(self):
        with tempfile.TemporaryDirectory() as d:
            out, runs = self.run_client(Path(d), 8)
            self.assertEqual(runs, 2, out)
            self.assertIn("robot-a joined again; connecting again to follow", out)
            self.assertIn("following robot-a", out)
            # every run follows the same player, by the command line only (no keyboard)
            args = (Path(d) / "args").read_text().splitlines()
            self.assertEqual(len(args), 2)
            self.assertTrue(all("+spy robot-a" in a and "-connect doom.house.svc.cluster.local:10666" in a for a in args), args)

    def test_a_failed_reconnect_is_tried_again_not_the_end(self):
        with tempfile.TemporaryDirectory() as d:
            out, runs = self.run_client(Path(d), 10, FAIL_RUN="2")
            self.assertEqual(runs, 3, out)   # the first, the one that did not connect, the one that follows again
            self.assertIn("Odamex exited before connecting", out)

    def test_a_steady_player_is_not_followed_again(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            (home / "runs").write_text("1")   # the fake's "first run" (the one where robot-a reconnects) is already past
            out, runs = self.run_client(home, 6)
            self.assertEqual(runs, 2, out)    # one run here
            self.assertNotIn("joined again", out)


if __name__ == "__main__":
    unittest.main()
