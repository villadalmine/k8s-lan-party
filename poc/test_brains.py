#!/usr/bin/env python3
"""poc/brains.py (#129): the brains' file is read strictly; the effective profile is the environment's, else the host's choice, else
the file's; a robot's frags and deaths come from the server's obituaries and its current session from the server's own playerlist."""
from __future__ import annotations

import json
import subprocess
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import brains  # noqa: E402

GOOD = """# a comment
profiles:
  pattern:
    level: 0
    perception: none
    decision: pattern
  reflex:
    level: 1          # trailing comment
    perception: screen
    decision: rules
    fps: 5
robots:
  robot-a: reflex
  robot-b: pattern
"""


class File(unittest.TestCase):
    def test_the_repos_own_file_is_valid(self):
        cfg = brains.load(HERE / "brains.yaml")
        self.assertEqual(set(cfg["robots"]), set(brains.ROBOTS))

    def test_a_good_file_reads_into_two_levels(self):
        cfg = brains.validate(brains.parse(GOOD))
        self.assertEqual(cfg["profiles"]["reflex"], {"level": 1, "perception": "screen", "decision": "rules", "fps": 5})
        self.assertEqual(cfg["robots"], {"robot-a": "reflex", "robot-b": "pattern"})

    def test_refused(self):
        bad = {
            "an unknown top key": GOOD.replace("robots:", "extra:\n  x: 1\nrobots:"),
            "an unknown profile key": GOOD.replace("    fps: 5", "    fps: 5\n    gpu: 1"),
            "a profile the brain does not run": GOOD.replace("  pattern:\n", "  detector:\n").replace("robot-b: pattern", "robot-b: detector"),
            "a robot that is not the house's": GOOD + "  robot-c: reflex\n",
            "a robot on a missing profile": GOOD.replace("robot-b: pattern", "robot-b: random"),
            "a level that needs a GPU": GOOD.replace("level: 1", "level: 5"),
            "a perception it does not know": GOOD.replace("perception: screen", "perception: radar"),
            "fps out of range": GOOD.replace("fps: 5", "fps: 60"),
            "a word for a number": GOOD.replace("level: 1", "level: one"),
            "a key twice": GOOD.replace("robot-b: pattern", "robot-b: pattern\n  robot-b: reflex"),
            "a tab": GOOD.replace("  robot-a", "\trobot-a"),
            "bad indentation": GOOD.replace("    decision: rules", "   decision: rules"),
            "no robots": GOOD.split("robots:")[0],
            "a robot left out": GOOD.replace("  robot-b: pattern\n", ""),
            "a robot as a block": GOOD.replace("robot-b: pattern", "robot-b:\n    x: 1"),
            "no space after the colon": GOOD.replace("robot-b: pattern", "robot-b:pattern"),
            "a negative level": GOOD.replace("level: 0", "level: -7"),
            "a decision it does not know": GOOD.replace("decision: rules", "decision: magic"),
        }
        for why, text in bad.items():
            with self.assertRaises(brains.BrainsError, msg=why):
                brains.validate(brains.parse(text))


class Effective(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="brains-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cfg = brains.validate(brains.parse(GOOD))

    def test_the_file_then_the_hosts_choice_then_the_environment(self):
        self.assertEqual(brains.effective(self.cfg, self.tmp, {})["robot-b"], ("pattern", "brains.yaml"))
        brains.set_choice(self.tmp, "robot-b", "reflex", self.cfg)
        self.assertEqual(brains.effective(self.cfg, self.tmp, {})["robot-b"], ("reflex", "the host's choice"))
        self.assertEqual(brains.effective(self.cfg, self.tmp, {"HOUSE_BRAIN_B": "random"})["robot-b"], ("random", "HOUSE_BRAIN_B"))
        self.assertEqual(brains.effective(self.cfg, self.tmp, {})["robot-a"], ("reflex", "brains.yaml"), "the other robot unchanged")

    def test_a_choice_must_name_a_robot_and_a_profile_and_a_stale_one_is_ignored(self):
        for robot, prof in (("robot-c", "reflex"), ("robot-a", "detector")):
            with self.assertRaises(brains.BrainsError):
                brains.set_choice(self.tmp, robot, prof, self.cfg)
        (self.tmp / "house").mkdir(exist_ok=True)
        (self.tmp / "house" / "brains.json").write_text(json.dumps({"robot-a": "gone"}))   # a profile the file no longer has
        self.assertEqual(brains.effective(self.cfg, self.tmp, {})["robot-a"], ("reflex", "brains.yaml"))


class Difficulty(unittest.TestCase):
    """#190: tactical:easy, wherever a profile is named."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="brains-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cfg = brains.load(HERE / "brains.yaml")

    def test_only_a_known_difficulty_of_a_brain_that_aims(self):
        self.assertEqual(brains.split("tactical:easy", self.cfg["profiles"]), ("tactical", "easy"))
        self.assertEqual(brains.split("team", self.cfg["profiles"]), ("team", "hard"))
        for bad in ("tactical:god", "tactical:", "pattern:easy", "reflex:hard", "gone:easy", "tactical:easy:easy"):
            with self.assertRaises(brains.BrainsError, msg=bad):
                brains.set_choice(self.tmp, "robot-a", bad, self.cfg)
        got = brains.effective(brains.load(HERE / "brains.yaml"), None, {})   # the file's own robots: one easier, one at its best
        self.assertEqual((got["robot-a"][0], got["robot-b"][0]), ("tactical:normal", "tactical"))

    def test_the_hosts_choice_reaches_the_pod_and_the_status(self):
        brains.set_choice(self.tmp, "robot-a", "tactical:easy", self.cfg)
        self.assertEqual(brains.effective(self.cfg, self.tmp, {})["robot-a"], ("tactical:easy", "the host's choice"))
        for choice, runs in {"tactical:easy": "tactical:easy", "tactical:hard": "tactical", "team": "team"}.items():
            pod = subprocess.run(["bash", str(HERE / "doom" / "pod.sh"), "bot", "img", "a", choice], capture_output=True, text=True, check=True).stdout
            cmd = re.search(r'"(while .*)"\]', pod).group(1)
            row = brains.status([{"robot": "robot-a", "profile": choice, "level": 3, "from": "x"}],
                                {"items": [{"metadata": {"name": "doom-bot-a"}, "spec": {"containers": [{"command": ["sh", "-c", cmd]}]},
                                            "status": {"phase": "Running"}}]}, "", {"tactical": 3, "team": 3})[0]
            self.assertEqual((row["runs"], row["runs_level"]), (runs, 3))
        self.assertEqual(subprocess.run(["bash", str(HERE / "doom" / "pod.sh"), "bot", "img", "a", "pattern:easy"], capture_output=True).returncode, 2)

    def test_the_robot_and_the_host_know_the_same_difficulties(self):
        sys.path.insert(0, str(HERE / "doom"))
        import brain
        self.assertEqual(set(brains.SKILLS), set(brain.SKILLS))


LOG = """[21:00:00] robot-a has connected.
[21:00:01] robot-a joined the game.
[21:01:00] robot-b was splattered by robot-a's super shotgun.
[21:02:00] robot-a should have stood back.
[21:03:00] robot-b chewed on robot-a's boomstick.
[21:03:30] <CHAT> robot-b: robot-a's lucky
[21:04:00] robot-a was mowed down by robot-b's chaingun.
[21:05:00] (03): robot-a  - 10.42.4.67:10667 - time:300 - ping:29 - frags:1 - deaths:2
[21:06:00] (03): robot-a  - 10.42.4.67:10667 - time:360 - ping:29 - frags:2 - deaths:2
[21:07:00] robot-a disconnected. (2 FRAGS, 2 DEATHS)
"""


class Score(unittest.TestCase):
    def test_obituaries_count_kills_and_deaths_chat_and_joins_do_not(self):
        self.assertEqual(brains.score(LOG, "robot-a"), (2, 2))
        self.assertEqual(brains.score(LOG, "robot-b"), (1, 2))

    def test_a_robot_counts_under_every_name_the_server_gave_it(self):
        log = "robot-a was splattered by robot-b3's super shotgun.\nrobot-b3 should have stood back.\nrobot-b mows down a teammate.\n"
        self.assertEqual(brains.tally(log, "robot-b"), (0, 0, 0, 1))
        self.assertEqual(brains.tally(log, "robot-b3,robot-b"), (1, 1, 1, 1))
        self.assertEqual(brains.tally(log, "robot-b3,robot-b3"), (1, 1, 1, 0), "one name twice is one robot")
        self.assertEqual(brains.tally(log, ","), (0, 0, 0, 0))

    def test_the_session_is_the_servers_last_playerlist_line(self):
        self.assertEqual(brains.session(LOG, "robot-a"), (2, 2))
        self.assertIsNone(brains.session(LOG, "robot-b"))
        forged = LOG + "[21:08:00] <CHAT> eve: (03): robot-a  - 1.2.3.4:1 - time:1 - ping:1 - frags:999 - deaths:0\n"
        self.assertEqual(brains.session(forged, "robot-a"), (2, 2), "a player's chat line never sets the server's count")

    def test_server_lines_that_are_not_deaths_and_private_messages(self):
        extra = "\n".join(["[22:00:00] robot-a timed out.", "[22:00:01] robot-a became a spectator.", "[22:00:02] robot-a was kicked from the server!",
                           "[22:00:03] robot-a changed his name to x.", "[22:00:04] <PRIVMSG> eve (to bob): shot by robot-a."]) + "\n"
        self.assertEqual(brains.score(LOG + extra, "robot-a"), brains.score(LOG, "robot-a"))

    def test_status_joins_brains_pods_and_the_log(self):
        rows = brains.status(
            [{"robot": "robot-a", "profile": "reflex", "level": 1, "from": "brains.yaml"},
             {"robot": "robot-b", "profile": "pattern", "level": 0, "from": "the host's choice"}],
            {"items": [{"metadata": {"name": "doom-bot-a"}, "spec": {"containers": [{"command": ["sh", "-c", "BRAIN=reflex x"]}]},
                        "status": {"phase": "Running", "containerStatuses": [{"restartCount": 1}]}}]}, LOG)
        self.assertEqual({k: rows[0][k] for k in ("pod", "runs", "frags", "deaths", "session_frags", "restarts")},
                         {"pod": "running", "runs": "reflex", "frags": 2, "deaths": 2, "session_frags": 2, "restarts": 1})
        self.assertEqual((rows[1]["pod"], rows[1]["runs"]), ("absent", None))
        lv = brains.status([{"robot": "robot-a", "profile": "reflex", "level": 1, "from": "x"}],
                           {"items": [{"metadata": {"name": "doom-bot-a"}, "spec": {"containers": [{"command": ["sh", "-c", "BRAIN=pattern"]}]},
                                       "status": {"phase": "Running"}}]}, "", {"pattern": 0, "reflex": 1})
        self.assertEqual(lv[0]["runs_level"], 0, "the level of what the pod runs, not of the choice")


if __name__ == "__main__":
    unittest.main()
