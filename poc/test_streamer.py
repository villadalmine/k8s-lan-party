"""The streamer (docs/LIVE-PAGE.md L3, #113): LV06 panic makes it say offline and send nothing; LV10 its token only pushes pictures, and
a refused token stops it; the rate never passes 2 frames a second; a frame the spectator cannot give is skipped, never invented. End to
end against a real page server: what it pushes is what viewers read."""
from __future__ import annotations

import hashlib
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.request
from argparse import Namespace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "page"))
import page as pagemod  # noqa: E402
import streamer as st  # noqa: E402
import watcher  # noqa: E402
from test_live_page import jpeg  # noqa: E402

TOKEN = "stream-token-for-tests-0123456789abcdef"


class Fake:
    def __init__(self):
        self.posts, self.names, self.gate_says, self.frames = [], [], None, [jpeg(fill=b"f1"), jpeg(fill=b"f2")]
        self.views = [(0, "doom-watch-house", "robot-a")]
        self.code = 204
        self.fetched = []

    def fetch(self, pod="doom-watch-house"):
        self.fetched.append(pod)
        if not self.frames:
            raise watcher.NoFrame("none")
        return self.frames.pop(0)

    def post(self, path, body, players, name=None):
        self.posts.append((path, body, players))
        self.names.append(name)
        return self.code


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="streamer-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "tok").write_text(TOKEN + "\n")
        self.t = [0.0]
        self.sleeps = []

    def make(self, fake, url="http://127.0.0.1:1", fps=2.0, players=2, **kw):
        a = Namespace(url=url, token_file=str(self.tmp / "tok"), cacert=None, mesh="/nonexistent/mesh", state=str(self.tmp),
                      fps=fps, check=10.0, once=False)

        def sleep(s):
            self.sleeps.append(s)
            self.t[0] += s
        return st.Streamer(a, fetch=fake.fetch if fake else None, gate=lambda: fake.gate_says if fake else None,
                           players=lambda: players, post=fake.post if fake else None, sleep=sleep, clock=lambda: self.t[0],
                           views=(lambda: fake.views) if fake else None, **kw)


class Streamer(Base):
    def test_pushes_frames_with_the_player_count(self):
        f = Fake()
        s = self.make(f)
        s.run(once=True)
        s.run(once=True)
        self.assertEqual(f.posts, [("/api/v1/live/frame?view=0", jpeg(fill=b"f1"), 2), ("/api/v1/live/frame?view=0", jpeg(fill=b"f2"), 2)])
        self.assertEqual(f.names, ["robot-a", "robot-a"])

    def test_120_one_view_per_spectator_each_named_by_whom_it_follows(self):
        f = Fake()
        f.views = [(0, "doom-watch-house", "robot-a"), (1, "doom-watch-house-b", "robot-b")]
        s = self.make(f)
        s.run(once=True)
        self.assertEqual([p for p, _, _ in f.posts], ["/api/v1/live/frame?view=0", "/api/v1/live/frame?view=1"])
        self.assertEqual((f.fetched, f.names), (["doom-watch-house", "doom-watch-house-b"], ["robot-a", "robot-b"]))
        f.frames = [jpeg()]                                                       # one spectator gives nothing: the other still goes
        s.run(once=True)
        self.assertEqual((len(f.posts), s.failed), (3, 1))

    def test_120_views_are_read_from_the_pods(self):
        def pod(name, follow, phase="Running"):
            return {"metadata": {"name": name}, "status": {"phase": phase},
                    "spec": {"containers": [{"command": ["/usr/local/bin/watch-client.sh", "doom.house", "10666", follow, "host"]}]}}
        items = [pod("doom-watch-house-b", "robot-b"), pod("doom-server", "x"), pod("doom-watch-house", "robot-a"),
                 pod("doom-watch-house-c", "robot-c", "Pending"), pod("doom-watch-house-d", "Bad Name"), pod("doom-watch-romero", "romero"),
                 pod("doom-watch-house-e", "robot-e"), pod("doom-watch-house-x1", "robot-x")]
        self.assertEqual(st.views_of(items), [(0, "doom-watch-house", "robot-a"), (1, "doom-watch-house-b", "robot-b")])
        # a view's number is its pod's, not its place: with view 0 down, robot-b stays view 1 (never robot-b under robot-a's caption)
        self.assertEqual(st.views_of(items[:1]), [(1, "doom-watch-house-b", "robot-b")])
        # views 0 and 1 follow a house robot only; 2 and 3 a player's nickname only, never a robot's, a spectator's or a reserved name
        self.assertEqual(st.views_of([pod("doom-watch-house", "petersen")]), [])
        self.assertEqual(st.views_of([pod("doom-watch-house-c", "eagle-eye"), pod("doom-watch-house-d", "doomguy")]),
                         [(2, "doom-watch-house-c", "eagle-eye"), (3, "doom-watch-house-d", "doomguy")])
        going = pod("doom-watch-house-c", "eagle-eye")
        going["metadata"]["deletionTimestamp"] = "2026-12-01T10:00:00Z"   # a player who left: the host deletes the view, it is not streamed
        self.assertEqual(st.views_of([going]), [])
        for bad in ("robot-a", "watch-host", "host", "house", "Bad Name", "x", "a" * 16):
            with self.subTest(bad=bad):
                self.assertEqual(st.views_of([pod("doom-watch-house-c", bad)]), [])

    def test_120_a_failed_read_of_the_pods_keeps_the_views(self):
        f = Fake()
        s = self.make(f)
        s.run(once=True)
        f.views = None                                                            # the cluster did not answer
        self.t[0] += 11
        s.run(once=True)
        self.assertEqual(s.shown, [(0, "doom-watch-house", "robot-a")])

    def test_a_missing_frame_is_skipped(self):
        f = Fake()
        f.frames = []
        s = self.make(f)
        s.run(once=True)
        self.assertEqual((f.posts, s.failed), ([], 1))

    def test_lv06_panic_says_offline_once_and_sends_nothing(self):
        f = Fake()
        f.gate_says = "panic"
        s = self.make(f)
        s.run(once=True)
        self.t[0] += 11
        s.run(once=True)
        self.assertEqual([p for p, _, _ in f.posts], ["/api/v1/live/offline"])   # told once, no frame
        f.gate_says = None
        self.t[0] += 11
        s.run(once=True)
        self.assertEqual([p for p, _, _ in f.posts], ["/api/v1/live/offline", "/api/v1/live/frame?view=0"])

    def test_the_live_switch_holds_whoever_started_the_streamer(self):
        s = self.make(None)
        (self.tmp / "live.off").write_text("")
        self.assertEqual(s._gate(), "the live switch is off", "read before the engine: it holds while the engine is busy or down")
        (self.tmp / "live.off").unlink()
        self.assertEqual(s._gate(), "the host's status could not be read")

    def test_lv10_a_refused_token_stops_it(self):
        f = Fake()
        f.code = 401
        self.assertEqual(self.make(f).run(), st.REFUSED)

    def test_never_more_than_two_frames_a_second(self):
        f = Fake()
        f.frames = [jpeg()] * 5
        s = self.make(f, fps=30)
        f.code = 204
        calls = []
        s.step = lambda: calls.append(1) or (len(calls) < 5 or (_ for _ in ()).throw(st.Stop("enough")))
        s.run()
        self.assertTrue(self.sleeps and min(self.sleeps) >= 0.5, self.sleeps)

    def test_180_a_slow_players_count_never_holds_the_frames(self):
        """#180: party list took 5.2 s on the week demo, inside the frame loop (every 2 s while driving): the frames froze 5-7 s.
        The checks run in their own threads; the loop pushes frames while the count is still running, and none before the gate."""
        import time as _t
        f = Fake()
        f.code = 204
        order = []
        s = self.make(f)
        s.players = lambda: _t.sleep(1.5) or 3              # party list: seconds
        s.gate = lambda: order.append("gate") or None
        calls = []
        def step():
            order.append("frame")
            calls.append(1)
            if len(calls) >= 20:
                raise st.Stop("enough")
        s.step = step
        t0 = _t.monotonic()
        s.run()
        took = _t.monotonic() - t0
        self.assertLess(took, 1.2, f"{took:.1f} s for 20 frames: the players' count held them")
        self.assertEqual(order[0], "gate", "no frame before the first safety check")
        self.assertEqual(len(calls), 20)

    def test_180_threaded_a_panic_lets_go_of_a_driven_robot_without_the_frame_loop(self):
        """The safety thread sees panic and lets go itself, while the frame loop is stuck in a slow push."""
        import threading as _th, time as _t
        f = Fake()
        f.code = 204
        handed = []
        s = self.make(f, hand=lambda r, k: handed.append((r, list(k))) or True)
        s.a.check = 0.3
        says = {"gate": None}
        s.gate = lambda: says["gate"]
        s.house_open = lambda: True
        s._drive_loop = lambda: None                        # driving is not under test here: robot-a is driven already
        s.driven = {"robot-a": (("up",), 0.0)}
        stuck = _th.Event()
        def step(only=None):
            stuck.wait(5)                                   # a push to a hung page
            raise st.Stop("enough")
        s.step = step
        t = _th.Thread(target=s.run, daemon=True)
        t.start()
        _t.sleep(0.5)
        says["gate"] = "panic"
        deadline = _t.monotonic() + 3
        while _t.monotonic() < deadline and ("robot-a", []) not in handed:
            _t.sleep(0.05)
        self.assertIn(("robot-a", []), handed, "the stop waited for the frame loop")
        self.assertEqual(s.driven, {})
        stuck.set()
        t.join(5)

    def test_180_threaded_a_players_count_before_the_gate_is_no_first_check(self):
        import threading as _th, time as _t
        f = Fake()
        f.code = 204
        s = self.make(f)
        s.players = lambda: 3                               # fast
        gate_free = _th.Event()
        s.gate = lambda: gate_free.wait(5) and None         # slow: the engine busy
        frames = []
        s.step = lambda only=None: frames.append(1) or (_ for _ in ()).throw(st.Stop("enough"))
        t = _th.Thread(target=s.run, daemon=True)
        t.start()
        _t.sleep(0.6)
        self.assertEqual(frames, [], "a frame before the gate answered")
        self.assertIsNone(s.snapshot, "the players' count made the first snapshot")
        gate_free.set()
        t.join(5)
        self.assertEqual(frames, [1])

    def test_no_clear_text_url_but_the_loopback(self):
        args = ["run", "--token-file", str(self.tmp / "tok"), "--once"]
        self.assertEqual(st.main([*args, "--url", "http://page.example.org"]), 2)

    def test_the_token_file_must_hold_a_token(self):
        (self.tmp / "tok").write_text("short\n")
        with self.assertRaises(SystemExit):
            self.make(Fake())


class EndToEnd(Base):
    def test_what_it_pushes_is_what_viewers_read_and_offline_reaches_them(self):
        page = pagemod.Page(self.tmp / "page", {"access_log": 0, "socket_timeout_seconds": 2})
        (self.tmp / "page" / "stream.sha256").write_text(hashlib.sha256(TOKEN.encode()).hexdigest() + "\n")
        srv = pagemod.make_server(page, "127.0.0.1:0")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        url = f"http://127.0.0.1:{srv.server_address[1]}"
        f = Fake()
        s = self.make(None, url=url, players=1)
        s.fetch, s.gate, s.views = f.fetch, (lambda: f.gate_says), (lambda: f.views)
        s.run(once=True)
        with urllib.request.urlopen(url + "/api/v1/live/frame") as r:
            self.assertEqual(r.read(), jpeg(fill=b"f1"))
        f.gate_says = "panic"
        self.t[0] += 11
        s.run(once=True)
        with urllib.request.urlopen(url + "/api/v1/live") as r:
            self.assertIn(b'"live": false', r.read())
        (self.tmp / "tok").write_text("another-token-that-the-page-does-not-know-0123\n")
        f.gate_says = None
        self.t[0] += 11
        self.assertEqual(self.make(None, url=url).run(once=True), 0)   # its fetch fails (no cluster): nothing pushed, no crash


class Drive(Base):
    """#122: the streamer pulls the held keys and hands them to the robots; it never takes anything else from the page."""

    def drv(self, answers):
        self.handed, self.asked = [], []

        def get(path):
            self.asked.append(path)
            return answers.pop(0) if answers else (200, {"robots": {}})
        s = self.make(None, get=get, hand=lambda r, k: self.handed.append((r, k)) or True, house_open=lambda: True)
        return s

    def test_lv19_keys_reach_only_their_robot_changes_and_refreshes_only(self):
        s = self.drv([(200, {"robots": {"robot-a": {"hold": ["up", "fire"], "left": 100}}})] * 2 +
                     [(200, {"robots": {"robot-a": {"hold": ["up", "fire", "Return"], "left": 99}}})])
        s.drive_step(True)
        self.assertEqual(self.handed, [("robot-a", ["fire", "up"])])
        s.drive_step(True)
        self.assertEqual(len(self.handed), 1, "the same keys within the refresh: not written again")
        self.t[0] += 0.6
        s.drive_step(True)
        self.assertEqual(self.handed[-1][0], "robot-a")
        self.assertNotIn("Return", self.handed[-1][1] if self.handed[-1][1] else [], "a key not in the list never reaches a robot")

    def test_a_taken_robot_with_no_key_is_told_so_again_and_a_free_one_is_not(self):
        s = self.drv([(200, {"robots": {"robot-b": {"hold": [], "left": 100}}})] * 5)
        for _ in range(5):
            s.drive_step(True)
            self.t[0] += 0.6
        self.assertEqual(self.handed, [("robot-b", [])] * 5, "between two keys the robot's file stays fresh: it waits for its driver")
        s.drive_step(True)   # nobody drives now: nothing more is written, and 1.5 s later the robot plays on its own
        self.t[0] += 0.6
        s.drive_step(True)
        self.assertEqual(len(self.handed), 5)

    def test_lv19_closed_lets_go_at_once_and_then_stops_asking(self):
        s = self.drv([(200, {"robots": {"robot-b": {"hold": ["left"], "left": 100}}})])
        s.drive_step(True)
        s.drive_step(False)
        self.assertEqual(self.handed, [("robot-b", ["left"]), ("robot-b", [])])
        self.assertTrue(self.asked[-1].endswith("open=0"), "the page is told closed")
        n = len(self.asked)
        s.drive_step(False)
        self.assertEqual(len(self.asked), n, "closed: no more pulls")

    def test_lv19_a_refused_token_stops_and_a_player_is_never_handed_keys(self):
        s = self.drv([(200, {"robots": {"petersen": {"hold": ["up"]}, "robot-a": {"hold": ["up"]}}}), (401, None)])
        s.drive_step(True)
        self.assertEqual([r for r, _ in self.handed], ["robot-a"])
        self.t[0] += 0.6
        with self.assertRaises(st.Stop):
            s.drive_step(True)

    def test_lv19_a_page_hiccup_keeps_the_keys_and_a_bad_answer_never_crashes(self):
        s = self.drv([(200, {"robots": {"robot-a": {"hold": ["up"]}}}), (429, None), (500, None), (200, {"robots": "x"}), (200, [1])])
        s.drive_step(True)
        for _ in range(4):   # refused, failed, garbage: nothing handed (no flicker); the robot drops stale keys on its own after 1.5 s
            self.t[0] += 0.6
            s.drive_step(True)
        self.assertEqual(self.handed, [("robot-a", ["up"])])

    def test_lv19_the_page_is_asked_at_most_twice_a_second(self):
        s = self.drv([])
        for _ in range(8):
            s.drive_step(True)
            self.t[0] += 0.125
        self.assertEqual(len(self.asked), 2)

    def test_lv18_the_live_switch_stops_a_driven_robot_on_the_next_tick(self):
        s = self.drv([(200, {"robots": {"robot-a": {"hold": ["up"]}}})])
        s.drive_open = True
        s.drive_step(True)
        (self.tmp / st.LIVE_OFF).write_text("")
        s.views = lambda: []
        s.run(once=True)   # the fake gate never reads the switch: only the per-tick read while someone drives can stop it
        self.assertEqual(self.handed[-1], ("robot-a", []))

    def test_lv18_closed_is_said_again_until_the_page_heard_it(self):
        s = self.drv([(200, {"robots": {"robot-a": {"hold": ["up"]}}}), (0, None), (200, {"robots": {}})])
        s.drive_step(True)
        s.drive_step(False)                       # the page did not answer: the robot lets go anyway
        self.assertEqual(self.handed[-1], ("robot-a", []))
        s.drive_step(False)                       # said again, heard
        n = len(self.asked)
        s.drive_step(False)
        self.assertEqual(len(self.asked), n)


class FastDrive(Base):
    """#172: one long-lived channel per driven robot, and a pull the page holds until the keys change."""

    def test_a_channel_writes_one_line_per_held_set_and_is_opened_again_when_it_broke(self):
        made = []

        class P:
            def __init__(self, argv, **kw):
                self.argv, self.lines, self.dead = argv, [], False
                outer = self
                class In:
                    def write(self, x): outer.lines.append(x)
                    def flush(self):
                        if outer.dead: raise BrokenPipeError()
                    def close(self): pass
                self.stdin = In()
                made.append(self)
            def poll(self): return 1 if self.dead else None
            def terminate(self): pass
            def wait(self, timeout=None): return 0
            def kill(self): pass
        ch = st.KeyChannel("kc", "doom-bot-a", popen=P)
        self.assertTrue(ch.send('{"hold": ["up"]}'))
        self.assertEqual(made[0].lines, ['{"hold": ["up"]}\n'])
        self.assertIn("-i", made[0].argv)
        self.assertNotIn("up", " ".join(made[0].argv), "the keys go on stdin, never in the command line")
        made[0].dead = True
        self.assertFalse(ch.send('{"hold": []}'))

    def test_the_pull_carries_wait_and_since_once_the_page_answers_a_version(self):
        asked = []
        answers = [(200, {"robots": {}, "version": 3}), (200, {"robots": {"robot-a": {"hold": ["up"]}}, "version": 4}),
                   (200, {"robots": {"robot-a": {"hold": ["up"]}}, "version": 4})]
        s = self.make(None, get=lambda path: asked.append(path) or answers.pop(0), hand=lambda r, k: True, house_open=lambda: True)
        s.drive_step(True)
        self.assertNotIn("wait=", asked[0], "the first pull learns whether the page holds")
        self.t[0] += 0.1
        s.drive_step(True)
        self.assertEqual(len(asked), 1, "at least DRIVE_GAP between pulls: the page's limit is 4 a second")
        self.t[0] += st.DRIVE_GAP + 0.01                     # less than DRIVE_PULL: a holding page is asked sooner
        s.drive_step(True)
        self.assertIn("wait=8&since=3", asked[1], "idle: a long wait")
        self.t[0] += st.DRIVE_GAP + 0.01
        s.drive_step(True)
        self.assertIn("wait=0.5&since=4", asked[2], "keys held: back every half second to keep the robot's file fresh")

    def test_a_failed_pull_falls_back_to_the_plain_poll_and_a_stop_is_never_undone(self):
        asked = []
        answers = [(200, {"robots": {}, "version": 3}), (0, None)]
        s = self.make(None, get=lambda path: asked.append(path) or answers.pop(0), hand=lambda r, k: True, house_open=lambda: True)
        s.drive_step(True)
        self.t[0] += st.DRIVE_GAP + 0.01
        s.drive_step(True)
        self.assertFalse(s.drive_holds, "a failed pull: no more held pulls")
        self.t[0] += st.DRIVE_GAP + 0.01
        s.drive_step(True)
        self.assertEqual(len(asked), 2, "after a failure: DRIVE_PULL apart, not a tight loop")
        handed = []
        s2 = self.make(None, get=lambda path: (200, {"robots": {"robot-a": {"hold": ["up"]}}, "version": 5}),
                       hand=lambda r, k: handed.append((r, k)) or True, house_open=lambda: True)
        s2.blocked = "panic"                                 # the stop came while the pull was out
        s2.drive_step(True)
        self.assertNotIn(("robot-a", ["up"]), handed)
        self.assertEqual(s2.driven, {})

    def test_an_older_page_without_a_version_is_polled_as_before(self):
        asked = []
        s = self.make(None, get=lambda path: asked.append(path) or (200, {"robots": {}}), hand=lambda r, k: True, house_open=lambda: True)
        s.drive_step(True)
        s.drive_step(True)
        self.assertEqual(len(asked), 1, "no version: at most every DRIVE_PULL")
        self.assertNotIn("wait=", asked[0])

if __name__ == "__main__":
    unittest.main()
