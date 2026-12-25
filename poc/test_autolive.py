"""The live page on its own (#119, poc/page/autolive.py): on the air whenever the cluster is up, off the air when it is down or the live
switch is off; it starts only what is missing of a house the operator made, never makes or opens one, and restarts a dead streamer with a
growing pause, except one the page refused. No cluster: the API server, kubectl and the streamer are fakes."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "page"))
import autolive  # noqa: E402

ALL = list(autolive.HOUSE_PODS)


class Child:
    _n = 1000

    def __init__(self):
        Child._n += 1
        self.pid, self.code, self.terminated = Child._n, None, False

    def poll(self):
        return self.code

    def terminate(self):
        self.terminated, self.code = True, 0

    def wait(self, timeout=None):
        return self.code

    def kill(self):
        self.code = -9


class Cluster:
    """kubectl and mesh as the fake sees them: is the API ready, does the house exist, which pods it has, what ran."""

    def __init__(self):
        self.up, self.house, self.pods, self.calls, self.silent = True, True, list(ALL), [], False

    def run(self, argv, timeout=60):
        self.calls.append(argv[1:])
        out, code = "", 0
        if argv[1:] == ["get", "--raw", "/readyz"]:
            out, code = ("ok", 0) if self.up else ("", 1)
        elif self.silent and argv[1:2] == ["get"]:
            raise subprocess.TimeoutExpired(argv, timeout)
        elif argv[1:3] == ["get", "namespace"]:
            out = "namespace/house" if self.house else ""
        elif argv[1:3] == ["get", "pods"]:
            out = json.dumps({"items": [{"metadata": {"name": p}} for p in self.pods]}) if self.house else json.dumps({"items": []})
        elif argv[1:] == ["host", "house", "start"]:
            self.pods = list(ALL)
            out = "house: the match runs"
        elif argv[1:] == ["host", "house", "sync"]:
            out, code = self.sync
        return subprocess.CompletedProcess(argv, code, out, "")

    sync = ("", 0)   # what `mesh host house sync` prints and its exit code (#152)


class AutoTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        (self.dir / "page").mkdir()
        (self.dir / "page" / "stream.token").write_text("x" * 40)
        self.cluster, self.children, self.said, self.now = Cluster(), [], [], [0.0]
        a = Namespace(url="https://page.example.org", cacert=None, mesh=str(self.dir / "mesh"), state=str(self.dir), check=30.0)

        def spawn():
            c = Child()
            self.children.append(c)
            return c
        self.auto = autolive.Auto(a, run=self.cluster.run, spawn=spawn, sleep=lambda s: None, clock=lambda: self.now[0],
                                  say=self.said.append)

    def mesh_calls(self):
        return [c for c in self.cluster.calls if c[:1] == ["host"]]

    def test_up_with_its_house_streams(self):
        self.auto.step()
        self.assertEqual(len(self.children), 1)
        self.assertEqual(self.mesh_calls(), [["host", "house", "sync"]], "a house that runs is only synced (#152), never started")
        self.assertEqual((self.dir / "house" / "streamer.pid").read_text().strip(), str(self.children[0].pid),
                         "the pid is where mesh host live status and live off look")
        self.auto.step()
        self.assertEqual(len(self.children), 1, "one streamer, not one per pass")

    def test_133_a_team_match_that_lost_its_red_robots_gets_them_back_and_a_deathmatch_needs_none(self):
        a = autolive.Auto.__new__(autolive.Auto)
        started, said = [], []
        a.house_pods = lambda: list(ALL)
        a.say = said.append
        a.last, a.house_runs, a.behind = None, False, []
        class A: mesh = "mesh"
        a.a = A()
        def run(argv, timeout=0):
            started.append(argv[1:])
            return subprocess.CompletedProcess(argv, 0, "house: the match runs", "")
        a.run_cmd = run
        a.team = False
        a.ensure_house()
        self.assertEqual(started, [])
        a.team = True
        a.ensure_house()
        self.assertEqual(started, [["host", "house", "start"]])
        self.assertTrue(any("doom-bot-c, doom-bot-d" in x for x in said), said)

    def test_207_what_a_new_version_left_behind_is_started_again(self):
        def pod(name, image, **labels):
            return {"metadata": {"name": name, "labels": labels}, "spec": {"containers": [{"image": image}]}}
        rest = [n for n in ALL if n != "doom-server"]
        match = pod("doom-x", "new", **{"agones.dev/role": "gameserver"})
        for server, image, checkout, passes, want in (
                (match, "old", "new", (0,), 1), (match, "new", "new", (0,), 0),
                (match, "older", "newer", (0,), 0),   # this checkout is another version: a start would change the match, which nobody asked for
                (match, "stuck", "new", (0, 30, 60, autolive.BEHIND_RETRY + 1), 2),   # a robot that start leaves as it is: not at every check
                (pod("doom-server", "new"), "old", "new", (0,), 0)):   # a plain pod: its host upgrades with a stop and a start
            calls, self.auto.tried = [], None

            def run(argv, timeout=0):
                calls.append(argv[1:])
                out = checkout if "--name" in argv else "namespace/house" if "namespace" in argv else json.dumps({"items": [server, *(pod(n, image) for n in rest)]}) if "pods" in argv else "ok"
                return subprocess.CompletedProcess(argv, 0, out, "")
            self.auto.run_cmd = run
            for self.now[0] in passes:
                self.auto.ensure_house()
                self.assertTrue(self.auto.house_runs, "the parties and views are synced all the same")
            self.assertEqual(calls.count(["host", "house", "start"]), want, (server["metadata"]["name"], image))
        self.assertTrue(any("runs this version, doom-bot-a" in x for x in self.said), self.said)

    def test_a_missing_pod_is_started_again(self):
        self.cluster.pods = ["doom-server"]
        self.auto.step()
        self.assertEqual(self.mesh_calls(), [["host", "house", "start"], ["host", "house", "sync"]])
        self.auto.step()
        self.assertEqual([c for c in self.mesh_calls() if c[2] == "start"], [["host", "house", "start"]], "only while something is missing")

    def test_152_every_check_syncs_the_parties_and_views_and_says_only_what_changed(self):
        self.cluster.sync = ("party: alice -> house: active: ports 10666/UDP\nhouse: eagle-eye gets a view", 0)
        self.auto.step()
        self.assertIn("party: alice -> house: active: ports 10666/UDP", self.said)
        self.assertIn("house: eagle-eye gets a view", self.said)
        self.cluster.sync = ("", 0)
        n = len(self.said)
        self.auto.step()
        self.assertEqual(self.mesh_calls().count(["host", "house", "sync"]), 2)
        self.assertEqual(self.said[n:], [], "nothing changed: nothing said")

    def test_152_a_failed_sync_is_said_and_never_runs_the_admission_tick(self):
        self.cluster.sync = ("", 1)
        self.auto.step()
        self.assertIn("house sync: exit 1", self.said)
        self.assertFalse([c for c in self.cluster.calls if c[:2] in (["host", "auto"], ["host", "reap"], ["host", "kick"])])
        self.assertEqual(len(self.children), 1, "the streamer runs anyway")

    def test_152_a_line_that_repeats_or_a_failure_that_stays_is_said_once(self):
        self.cluster.sync = ("house: its server did not answer playerlist: in-game names not checked this time (#148)", 0)
        for _ in range(3):
            self.auto.step()
        self.assertEqual(sum("did not answer playerlist" in x for x in self.said), 1)
        self.cluster.sync = ("", 3)
        for _ in range(3):
            self.auto.step()
        self.assertEqual(self.said.count("house sync: exit 3"), 1)

    def test_152_the_streamer_is_seen_to_before_the_sync(self):
        order = []
        spawn = self.auto.spawn
        self.auto.spawn = lambda: (order.append("streamer"), spawn())[1]
        run = self.auto.run_cmd
        self.auto.run_cmd = lambda argv, timeout=60: (order.append("sync") if argv[1:] == ["host", "house", "sync"] else None, run(argv, timeout))[1]
        self.auto.step()
        self.assertEqual(order, ["streamer", "sync"], "a sync waiting on the engine's lock never delays the streamer")

    def test_152_no_house_or_a_cluster_down_syncs_nothing(self):
        self.cluster.house = False
        self.auto.step()
        self.cluster.house, self.cluster.up = True, False
        self.auto.step()
        self.assertNotIn(["host", "house", "sync"], self.mesh_calls())

    def test_it_never_makes_or_opens_a_house(self):
        self.cluster.house = False
        for _ in range(3):
            self.auto.step()
        self.assertEqual(self.mesh_calls(), [], "no house init, no house open: broadcasting stays the operator's choice")
        self.assertTrue(any("no house" in m for m in self.said))

    def test_a_cluster_down_touches_nothing_and_says_it_once(self):
        self.cluster.up = False
        for _ in range(3):
            self.auto.step()
        self.assertEqual(self.mesh_calls(), [])
        self.assertEqual(sum("does not answer" in m for m in self.said), 1)
        self.cluster.up = True
        self.auto.step()
        self.assertTrue(self.said[-1].endswith("the house match runs") or "runs" in " ".join(self.said[-2:]))

    def test_a_dead_streamer_comes_back_with_a_growing_pause(self):
        self.auto.step()
        self.children[0].code = 3
        self.auto.step()                  # it notices, waits 5 s
        self.assertEqual(len(self.children), 1)
        self.now[0] = 6
        self.auto.step()
        self.assertEqual(len(self.children), 2)
        self.children[1].code = 3
        self.auto.step()
        self.now[0] = 12                  # 10 s now: not yet
        self.auto.step()
        self.assertEqual(len(self.children), 2)
        self.now[0] = 17
        self.auto.step()
        self.assertEqual(len(self.children), 3)
        self.now[0] = 100                 # this one lives past a minute: the pause is short again
        self.auto.step()
        self.children[2].code = 3
        self.auto.step()
        self.now[0] = 106
        self.auto.step()
        self.assertEqual(len(self.children), 4)

    def test_a_refused_token_stops_for_good(self):
        self.auto.step()
        self.children[0].code = autolive.REFUSED
        self.assertEqual(self.auto.loop(), autolive.REFUSED)
        self.assertEqual(len(self.children), 1)
        self.assertTrue(any("refused the stream token" in m for m in self.said))

    def test_the_switch_off_stops_and_keeps_it_off_and_leaves_the_house(self):
        self.auto.step()
        (self.dir / "live.off").write_text("")
        self.auto.step()
        self.assertTrue(self.children[0].terminated, "off stops the streamer (it tells the page offline)")
        self.assertFalse((self.dir / "house" / "streamer.pid").exists())
        for _ in range(3):
            self.now[0] += 400
            self.auto.step()
        self.assertEqual(len(self.children), 1, "kept off")
        self.assertNotIn(["host", "house", "stop"], self.mesh_calls(), "the match and the demo keep running")
        (self.dir / "live.off").unlink()
        self.auto.step()
        self.assertEqual(len(self.children), 2, "on: it streams again at the next pass")

    def test_a_crash_is_not_a_refusal(self):
        self.auto.step()
        self.children[0].code = 1          # what Python exits with on any uncaught error
        self.auto.step()
        self.now[0] = 6
        self.auto.step()
        self.assertEqual(len(self.children), 2, "a crashed streamer is started again; only a refused token (4) stops it")

    def test_a_silent_cluster_starts_nothing(self):
        self.cluster.silent = True         # the API server answers /readyz but times out on the house's reads
        for _ in range(3):
            self.auto.step()
        self.assertEqual(self.mesh_calls(), [], "not knowing the pods is not every pod missing")
        self.assertEqual(sum("not about the house" in m for m in self.said), 1)

    def test_stop_ends_the_child(self):
        self.auto.step()
        self.auto.stop()
        self.assertTrue(self.children[0].terminated)


class MainTest(unittest.TestCase):
    def test_arguments(self):
        self.assertEqual(autolive.main(["run", "--url", "http://page.example.org"]), 2, "the token never crosses a network in clear")
        self.assertEqual(autolive.main(["run", "--url", "https://page.example.org", "--check", "1"]), 2)
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        self.assertEqual(autolive.main(["run", "--url", "https://page.example.org", "--state", d]), 2, "no stream token")


if __name__ == "__main__":
    unittest.main()
