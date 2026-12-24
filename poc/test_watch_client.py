"""poc/doom/watch-client.sh, the spectator behind /live and the host's views (#120): it follows its player again when that player leaves
and joins the game again. The house's robots reconnect every 10 minutes, and a spectator that followed once stayed on a fixed spot for
days. The real script runs here with a fake Odamex, a fake Xvfb and a fake frame stream; no game, no display."""
from __future__ import annotations

import os
import signal
import subprocess
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parent / "doom" / "watch-client.sh"

# The fake game writes what Odamex 12.3.0 writes to its log on connecting with +spy, in its order ("Following player" as soon as +spy
# runs, before the server announces the spectator), counts its runs, and on its first run plays $SCENARIO:
#   back    the followed player disconnects and joins again (robot-a every 10 minutes)
#   timeout the followed player's pod is removed (the server says it timed out) and it joins again
#   first   the followed player joins for the first time after the spectator connected (the house's start, poc-doom DM34)
#   other   another player disconnects and joins again
#   none    nothing happens
# Runs numbered $FAIL_FROM and later (up to $FAIL_TO) exit before connecting, as when the server still holds the old connection.
FAKE_ODAMEX = textwrap.dedent("""\
    #!/bin/bash
    mkdir -p "$HOME/.odamex"; log="$HOME/.odamex/odamex.log"
    n=$(( $(cat "$HOME/runs" 2>/dev/null || echo 0) + 1 )); echo "$n" >"$HOME/runs"
    echo "args: $*" >>"$HOME/args"
    [ "$n" -lt "${FAIL_FROM:-999}" ] || [ "$n" -gt "${FAIL_TO:-999}" ] || exit 1
    { echo "Requesting server state"; echo "MAP15: Shallow Complex"; echo "Following player 'robot-a'. Use 'spy' with no player name to unfollow.";
      echo "watch-host has connected."; } >>"$log"
    if [ "$n" = 1 ]; then
      sleep 1
      case "${SCENARIO:-none}" in
        back) printf '%s\\n' "robot-a disconnected. (3 FRAGS, 7 DEATHS)" "robot-a has connected." "robot-a joined the game." >>"$log" ;;
        timeout) printf '%s\\n' "robot-a timed out. (3 FRAGS, 7 DEATHS)" "robot-a has connected." "robot-a joined the game." >>"$log" ;;
        first) printf '%s\\n' "robot-a has connected." "robot-a joined the game." >>"$log" ;;
        other) printf '%s\\n' "robot-b disconnected. (1 FRAGS, 2 DEATHS)" "robot-b has connected." "robot-b joined the game." >>"$log" ;;
      esac
    fi
    [ -z "${IGNORE_TERM:-}" ] || trap '' TERM   # a game that ignores SIGTERM (SDL turns it into a quit event it may never handle)
    exec sleep 600
    """)


class WatchClientFollowsAgain(unittest.TestCase):
    def start(self, home: Path, **extra: str) -> subprocess.Popen:
        bin_ = home / "bin"
        bin_.mkdir()
        for name, body in (("odamex", FAKE_ODAMEX), ("Xvfb", '#!/bin/sh\necho x >>"$HOME/xvfb-runs"\nexec sleep 600\n'),
                           ("stream.py", "import os, time\nopen(os.environ['HOME'] + '/stream-runs', 'a').write('s\\n')\n"
                                         "time.sleep(float(os.environ.get('STREAM_EXIT', '600')))\n")):
            f = bin_ / name
            f.write_text(body)
            f.chmod(0o755)
        env = {"PATH": f"{bin_}:/usr/bin:/bin", "WATCH_HOME": str(home), "ODAMEX_DIR": str(bin_), "STREAM_PY": str(bin_ / "stream.py"),
               "WATCH_TOKEN": "a" * 64, "REJOIN_WAIT": "0", "RETRY_WAIT": "1", **extra}
        return subprocess.Popen(["bash", str(SCRIPT), "doom.house.svc.cluster.local", "10666", "robot-a", "host"], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)

    def run_client(self, home: Path, seconds: float, alive: bool = True, **extra: str) -> tuple[str, int]:
        proc = self.start(home, **extra)
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline and proc.poll() is None:
            time.sleep(0.2)
        running = proc.poll() is None
        if running:
            os.killpg(proc.pid, signal.SIGTERM)
        out = proc.communicate(timeout=15)[0]
        self.assertEqual(running, alive, out)
        self.addCleanup(lambda: proc.poll() is not None or os.killpg(proc.pid, signal.SIGKILL))
        return out, int((home / "runs").read_text())

    @staticmethod
    def count(home: Path, name: str) -> int:
        f = home / name
        return len(f.read_text().splitlines()) if f.is_file() else 0

    def test_it_connects_again_when_its_player_comes_back(self):
        with tempfile.TemporaryDirectory() as d:
            out, runs = self.run_client(Path(d), 8, SCENARIO="back")
            self.assertEqual(runs, 2, out)
            self.assertIn("connecting again to follow", out)
            # every run follows the same player, by the command line only (no keyboard)
            args = (Path(d) / "args").read_text().splitlines()
            self.assertTrue(len(args) == 2 and all("+spy robot-a" in a and "+vid_maxfps 35" in a and "-connect doom.house.svc.cluster.local:10666" in a for a in args), args)
            # the screen and the frame stream started once: a reconnect does not touch them
            self.assertEqual((self.count(Path(d), "xvfb-runs"), self.count(Path(d), "stream-runs")), (1, 1))

    def test_every_odamex_client_is_capped_at_35_frames_a_second(self):
        # #143: Odamex's default is 60 frames a second, drawn for nobody; 35 is Doom's own tic rate and Odamex's floor (v_video.cpp)
        for f in ("watch-client.sh", "client.sh", "play-client.sh"):
            launches = [l for l in (SCRIPT.parent / f).read_text().splitlines() if l.lstrip().startswith("./odamex ")]
            self.assertEqual(len(launches), 1, f)
            self.assertIn("+vid_maxfps 35 ", launches[0], f)

    def test_the_server_has_room_for_four_players_and_four_spectators(self):
        # #120: spectators are clients, not players; with the default 4 clients the house's views left no room for a player (DM36)
        server = (SCRIPT.parent / "server.sh").read_text()
        self.assertIn("dm) TYPE=1 PLAYERS=${PLAYERS:-4} CLIENTS=8 ;;", server)   # more only where seat-try.sh asks (#210)
        self.assertIn("+sv_maxplayers $PLAYERS +sv_maxclients $CLIENTS ", server)

    def test_a_player_that_timed_out_is_followed_again(self):
        with tempfile.TemporaryDirectory() as d:
            out, runs = self.run_client(Path(d), 8, SCENARIO="timeout")
            self.assertEqual(runs, 2, out)
            self.assertIn("robot-a joined the game; connecting again", out)

    def test_it_connects_again_when_the_match_is_a_new_one(self):
        with tempfile.TemporaryDirectory() as d:   # joined.py says once that the server does not have it (#207)
            ask = Path(d) / "bin2/joined.py"
            ask.parent.mkdir()
            ask.write_text('#!/bin/sh\n[ ! -e "$WATCH_HOME/said" ] || exec sleep 60\n: >"$WATCH_HOME/said"; sleep 1; : >"$2"\n')
            ask.chmod(0o755)
            out, runs = self.run_client(Path(d), 8, PATH=f"{ask.parent}:{d}/bin:/usr/bin:/bin")
            self.assertEqual(runs, 2, out)
            self.assertIn("does not have it any more", out)

    def test_a_first_join_connects_again_too(self):
        # Odamex says "Following player" before the target is in the game, and does not always follow it when it first joins
        with tempfile.TemporaryDirectory() as d:
            out, runs = self.run_client(Path(d), 6, SCENARIO="first")
            self.assertEqual(runs, 2, out)
            self.assertIn("connecting again to follow", out)

    def test_another_players_return_is_not_followed(self):
        with tempfile.TemporaryDirectory() as d:
            out, runs = self.run_client(Path(d), 6, SCENARIO="other")
            self.assertEqual(runs, 1, out)
            self.assertNotIn("connecting again", out)

    def test_a_failed_reconnect_is_tried_again_not_the_end(self):
        with tempfile.TemporaryDirectory() as d:
            out, runs = self.run_client(Path(d), 10, SCENARIO="back", FAIL_FROM="2", FAIL_TO="2")
            self.assertEqual(runs, 3, out)   # the first, the one that did not connect, the one that follows again
            self.assertIn("Odamex exited before connecting", out)

    def test_every_retry_failing_ends_the_pod_with_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            proc = self.start(Path(d), SCENARIO="back", FAIL_FROM="2")
            out = proc.communicate(timeout=30)[0]
            self.assertNotEqual(proc.returncode, 0, out)
            self.assertIn("could not follow robot-a again", out)
            self.assertEqual(int((Path(d) / "runs").read_text()), 4, out)   # the first and three tries

    def test_a_game_that_ignores_term_does_not_keep_the_pod_up(self):
        # the frame stream dies while the game runs: the script ends, and its cleanup kills a game deaf to SIGTERM within seconds
        with tempfile.TemporaryDirectory() as d:
            proc = self.start(Path(d), IGNORE_TERM="1", STREAM_EXIT="1")
            t = time.monotonic()
            out = proc.communicate(timeout=20)[0]
            self.assertLess(time.monotonic() - t, 12, out)
            self.assertNotEqual(proc.returncode, 0, out)
            self.assertIn("spectator or frame stream exited", out)
            alive = subprocess.run(["pgrep", "-f", f"{d}/bin/odamex|sleep 600"], capture_output=True, text=True).stdout.split()
            self.assertFalse([p for p in alive if Path(f"/proc/{p}/environ").exists() and d.encode() in Path(f"/proc/{p}/environ").read_bytes()],
                             "the game outlived the script")

    def test_a_stop_during_the_retries_stops_at_once(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            proc = self.start(home, SCENARIO="back", FAIL_FROM="2", RETRY_WAIT="5")
            deadline = time.monotonic() + 15
            def runs_now() -> int:
                f = home / "runs"
                return int(f.read_text() or 0) if f.is_file() else 0
            while time.monotonic() < deadline and runs_now() < 2:
                time.sleep(0.2)
            time.sleep(2.5)   # the second try failed (its game exited at once, seen within 1 s): the script is in its 5 s pause
            runs = int((home / "runs").read_text())
            t = time.monotonic()
            proc.send_signal(signal.SIGTERM)   # the pod is deleted while the script waits between tries
            out = proc.communicate(timeout=10)[0]
            self.assertLess(time.monotonic() - t, 2, out)
            self.assertEqual(proc.returncode, 143, out)
            self.assertEqual(int((home / "runs").read_text()), runs, "no game started after the stop: " + out)


if __name__ == "__main__":
    unittest.main()
