#!/usr/bin/env python3
"""Drive a house robot from the browser (#122, docs/LIVE-PAGE.md "Drive a robot", LV14-LV20): the page's side, through a real server as
poc/test_live_page.py does, and drive.py alone for the clock."""
from __future__ import annotations

import hashlib
import http.client
import json
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "page"))
import drive as drivemod  # noqa: E402
import page as pagemod  # noqa: E402
from test_live_page import STREAM, jpeg  # noqa: E402


def solve(challenge: str, bits: int) -> str:
    n = 0
    while True:
        d = hashlib.sha256(f"{challenge}:{n}".encode()).digest()
        if pagemod.leading_zero_bits(d) >= bits:
            return str(n)
        n += 1


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class DriveAlone(unittest.TestCase):
    """drive.py with a clock of the test's: leases, holds, the host's word."""

    def setUp(self):
        self.c = Clock()
        self.d = drivemod.Drive({"drive_rest_seconds": 0, "drive_state_per_second": 10 ** 6}, clock=self.c)   # rest and the pull limit: their own tests
        self.d.state(True)

    def test_lv17_a_held_set_goes_stale_and_the_lease_ends(self):
        tok, _ = self.d.claim("1.1.1.1", "robot-a", True)
        self.d.hold(tok, "1.1.1.1", ["up", "fire"])
        self.assertEqual(self.d.state(True), {"robot-a": {"hold": ["fire", "up"], "left": 180}})
        self.c.t += 2                                         # the tab closed: no repeat of the held set
        self.assertEqual(self.d.state(True)["robot-a"]["hold"], [])
        self.c.t += 179
        self.assertEqual(self.d.state(True), {}, "the lease ended: the robot is its brain's again")

    def test_lv17_a_renew_only_while_active_and_never_past_the_maximum(self):
        tok, _ = self.d.claim("1.1.1.1", "robot-a", True)
        for _ in range(3):                                    # active: renewed for 3 more minutes each time, up to 600 s in all
            for _ in range(5):                                # a key every 30 s (60 s without one ends the session)
                self.c.t += 30
                self.d.state(True)
                self.d.hold(tok, "1.1.1.1", ["up"])
            st = self.d.renew(tok, "1.1.1.1")
        self.assertEqual(st["left"], 600 - 450, "capped at 600 s from the start")
        for _ in range(5):
            self.c.t += 30
            self.d.state(True)
            if self.c.t < 1600:
                self.d.hold(tok, "1.1.1.1", ["up"])
        with self.assertRaises(drivemod.DriveRefusal):         # at 600 s the session ends, whatever was pressed
            self.d.hold(tok, "1.1.1.1", ["up"])
        tok2, _ = self.d.claim("2.2.2.2", "robot-b", True)
        self.c.t += 60
        self.d.state(True)
        with self.assertRaises(drivemod.DriveRefusal) as e:
            self.d.renew(tok2, "2.2.2.2")
        self.assertEqual(e.exception.error, "idle")

    def test_lv18_the_host_closes_or_goes_quiet_and_every_session_ends(self):
        self.d.claim("1.1.1.1", "robot-a", True)
        self.d.state(False)
        self.assertEqual(self.d.status(None, "1.1.1.1")["busy"], [])
        self.d.state(True)
        self.d.claim("1.1.1.1", "robot-a", True)
        self.c.t += 16                                        # no pull for drive_open_seconds: the host stopped, or lost the page
        self.assertEqual(self.d.status(None, "1.1.1.1"), {"open": False, "robots": ["robot-a", "robot-b"], "busy": [],
                                                          "keys": list(drivemod.DRIVE_KEYS), "session": None})

    def test_lv15_after_a_session_the_address_rests_and_an_idle_session_ends(self):
        self.d = drivemod.Drive({"drive_state_per_second": 10 ** 6}, clock=self.c)
        self.d.state(True)
        tok, _ = self.d.claim("1.1.1.1", "robot-a", True)
        self.d.release(tok, "1.1.1.1")
        with self.assertRaises(drivemod.DriveRefusal) as e:
            self.d.claim("1.1.1.1", "robot-a", True)
        self.assertEqual(e.exception.error, "rest")
        self.c.t += 121
        self.d.state(True)
        tok, _ = self.d.claim("1.1.1.1", "robot-a", True)
        self.c.t += 10; self.d.state(True); self.d.hold(tok, "1.1.1.1", ["up"])
        for _ in range(7):                            # no key for over a minute: the robot is free again
            self.c.t += 10; self.d.state(True)
        self.assertEqual(self.d.status(None, "2.2.2.2")["busy"], [])

    def test_lv14_zero_claims_an_hour_turns_driving_off(self):
        d = drivemod.Drive({"drive_claims_per_origin_hour": 0}, clock=self.c)
        d.state(True)
        with self.assertRaises(drivemod.DriveRefusal) as e:
            d.claim("1.1.1.1", "robot-a", True)
        self.assertEqual((e.exception.status, e.exception.error), (503, "off"))
        self.assertFalse(d.status(None, "1.1.1.1")["open"], "the page does not show the drive section")


class LongPull(unittest.TestCase):
    """#172: the host's pull is held until the keys change (or `wait` passes), so a key reaches the host at once."""

    def test_a_change_wakes_the_pull_and_no_change_waits_it_out(self):
        import time as _t
        d = drivemod.Drive({"drive_rest_seconds": 0, "drive_state_per_second": 10 ** 6})
        d.state(True)
        tok, _ = d.claim("1.1.1.1", "robot-a", True)
        _, v = d.state(True, with_version=True)
        out = {}
        def pull():
            t0 = _t.monotonic()
            out["robots"], out["v"] = d.state(True, wait=5, since=v, with_version=True)
            out["took"] = _t.monotonic() - t0
        th = threading.Thread(target=pull)
        th.start()
        _t.sleep(0.2)
        d.hold(tok, "1.1.1.1", ["up"])
        th.join(3)
        self.assertLess(out["took"], 1.0, "woken by the change, not by the 5 s wait")
        self.assertEqual(out["robots"]["robot-a"]["hold"], ["up"])
        self.assertGreater(out["v"], v)
        t0 = _t.monotonic()
        d.state(True, wait=0.4, since=out["v"])
        self.assertGreaterEqual(_t.monotonic() - t0, 0.35, "nothing changed: it waited")
        d.hold(tok, "1.1.1.1", ["up"])                              # the same set again: no change, no wake
        self.assertEqual(d.state(True, with_version=True)[1], out["v"])

    def test_a_robot_just_taken_wakes_the_host_before_any_key(self):
        d = drivemod.Drive()
        _, v = d.state(True, with_version=True)
        d.claim("9.9.9.9", "robot-a", True)
        robots, now = d.state(True, with_version=True)
        self.assertGreater(now, v, "the host's held pull comes back at the claim, not up to 8 s later")
        self.assertEqual(robots["robot-a"]["hold"], [])


class DrivePage(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="drive-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.page = pagemod.Page(self.tmp / "page", {"socket_timeout_seconds": 2, "access_log": 0, "difficulty": 4,
                                                      "puller_stale_seconds": 10 ** 8, "drive_rest_seconds": 0,
                                                      "drive_state_per_second": 10 ** 6})
        (self.tmp / "page" / "stream.sha256").write_text(hashlib.sha256(STREAM.encode()).hexdigest() + "\n")
        self.srv = pagemod.make_server(self.page, "127.0.0.1:0")
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.on_air()

    def http(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        if isinstance(body, (dict, list)):
            body, headers = json.dumps(body).encode(), {"Content-Type": "application/json", **(headers or {})}
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse()
        data = r.read()
        c.close()
        try:
            data = json.loads(data) if data else None
        except ValueError:
            pass
        return r.status, {k.lower(): v for k, v in r.getheaders()}, data

    def on_air(self, open_="1"):
        self.http("POST", "/api/v1/live/frame?view=0", jpeg(), {"Content-Type": "image/jpeg", "X-Live-Players": "2",
                                                                "Authorization": "Bearer " + STREAM, "X-Live-View-Name": "robot-a"})
        return self.http("GET", f"/api/v1/live/drive/state?open={open_}", headers={"Authorization": "Bearer " + STREAM})

    def claim(self, robot="robot-a", headers=None, challenge=None):
        c = challenge or self.http("GET", "/api/v1/challenge")[2]
        return self.http("POST", "/api/v1/live/drive", {"robot": robot, "challenge": c["challenge"],
                                                        "nonce": solve(c["challenge"], c["difficulty"])}, headers)

    def cookie(self, h) -> dict:
        return {"Cookie": h["set-cookie"].split(";")[0]}

    def test_lv14_a_solved_challenge_buys_one_session_in_a_cookie_only_that_browser_holds(self):
        code, h, body = self.claim()
        self.assertEqual(code, 201, body)
        flags = h["set-cookie"]
        for flag in ("HttpOnly", "Secure", "SameSite=Strict", "Path=/api/v1/live/drive"):
            self.assertIn(flag, flags)
        self.assertNotIn(h["set-cookie"].split(";")[0].split("=")[1], json.dumps(body), "the token is only in the cookie")
        self.assertEqual(body["session"]["robot"], "robot-a")
        self.assertEqual(self.http("GET", "/api/v1/live/drive", headers=self.cookie(h))[2]["session"]["robot"], "robot-a")

    def test_lv14_no_challenge_a_used_one_or_nothing_to_drive_buys_nothing(self):
        self.assertEqual(self.http("POST", "/api/v1/live/drive", {"robot": "robot-a", "challenge": "x", "nonce": "1"})[0], 403)
        c = self.http("GET", "/api/v1/challenge")[2]
        self.assertEqual(self.claim(challenge=c)[0], 201)
        self.http("POST", "/api/v1/live/drive/release", {}, {})   # no cookie: refused, the session stays
        self.assertEqual(self.claim("robot-b", challenge=c)[0], 409, "a challenge is spent once")
        self.assertEqual(self.claim("player-x")[0], 400, "a player is never driven")
        self.on_air("0")
        c = self.http("GET", "/api/v1/challenge")[2]
        self.assertEqual(self.claim("robot-b", challenge=c)[0], 503)
        self.on_air("1")
        self.assertEqual(self.claim("robot-b", challenge=c)[0], 201, "refused while closed, the challenge was not spent")

    def test_lv15_one_robot_per_session_one_session_per_address_one_driver_per_robot(self):
        self.assertEqual(self.claim("robot-a")[0], 201)
        code, _, body = self.claim("robot-b")
        self.assertEqual((code, body["error"]), (409, "one-each"))
        self.page.drive.claims.clear()
        self.page.drive.sessions = {k: {**v, "origin": "9.9.9.9"} for k, v in self.page.drive.sessions.items()}   # robot-a: another's
        code, _, body = self.claim("robot-a")
        self.assertEqual((code, body["error"]), (409, "busy"))

    def test_lv16_keys_only_from_the_list_never_text_and_only_with_the_session(self):
        _, h, _ = self.claim()
        ck = self.cookie(h)
        self.assertEqual(self.http("POST", "/api/v1/live/drive/keys", {"hold": ["up", "fire"]}, ck)[0], 200)
        for bad in (["Return"], ["grave"], ["up", "up2"], "up", [["up"]], ["say hello"], list(drivemod.DRIVE_KEYS) + ["up"]):
            self.assertEqual(self.http("POST", "/api/v1/live/drive/keys", {"hold": bad}, ck)[0], 400, bad)
        self.assertEqual(self.http("POST", "/api/v1/live/drive/keys", {"hold": ["up"], "text": "x"}, ck)[0], 400)
        self.assertEqual(self.http("POST", "/api/v1/live/drive/keys", {"hold": ["up"]})[0], 401, "no cookie, no keys")
        self.assertEqual(self.http("POST", "/api/v1/live/drive/keys", {"hold": ["up"]}, {"Cookie": "drive=" + "0" * 64})[0], 401)

    def test_lv16_a_stolen_cookie_from_another_address_is_refused(self):
        _, h, _ = self.claim()
        tok = h["set-cookie"].split(";")[0].split("=")[1]
        with self.assertRaises(drivemod.DriveRefusal) as e:
            self.page.drive.hold(tok, "203.0.113.7", ["up"])
        self.assertEqual(e.exception.error, "other-address")

    def test_lv16_a_cross_site_post_is_refused_and_flooding_is_limited(self):
        _, h, _ = self.claim()
        ck = self.cookie(h)
        self.assertEqual(self.http("POST", "/api/v1/live/drive/keys", {"hold": ["up"]}, {**ck, "Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.http("POST", "/api/v1/live/drive/keys", b"hold=up", {**ck, "Content-Type": "text/plain"})[0], 415)
        codes = [self.http("POST", "/api/v1/live/drive/keys", {"hold": ["up"]}, ck)[0] for _ in range(25)]
        self.assertIn(429, codes)

    def test_lv18_only_the_stream_token_pulls_and_the_host_sees_keys_not_who(self):
        _, h, _ = self.claim()
        self.http("POST", "/api/v1/live/drive/keys", {"hold": ["left", "fire"]}, self.cookie(h))
        self.assertEqual(self.http("GET", "/api/v1/live/drive/state?open=1")[0], 401)
        self.assertEqual(self.http("GET", "/api/v1/live/drive/state?open=1", headers={"Authorization": "Bearer nope"})[0], 401)
        code, _, body = self.on_air()
        self.assertEqual(code, 200)
        self.assertEqual(body["robots"]["robot-a"]["hold"], ["fire", "left"])
        self.assertNotIn("127.0.0.1", json.dumps(body), "the host never learns who drives")

    def test_lv18_offline_and_a_closed_page_cut_every_session(self):
        _, h, _ = self.claim()
        self.http("POST", "/api/v1/live/offline", b"", {"Authorization": "Bearer " + STREAM})
        self.assertEqual(self.http("POST", "/api/v1/live/drive/keys", {"hold": ["up"]}, self.cookie(h))[0], 401)
        self.on_air()
        _, h, _ = self.claim()
        (self.tmp / "page" / "closed").write_text("maintenance\n")
        if self.page.operator_closed():
            self.on_air()
            self.assertEqual(self.http("POST", "/api/v1/live/drive/keys", {"hold": ["up"]}, self.cookie(h))[0], 401)

    def test_lv18_the_hosts_pulls_never_spend_the_frames_budget(self):
        for _ in range(3):
            self.assertEqual(self.on_air()[0], 200)
        codes = [self.http("POST", "/api/v1/live/frame?view=0", jpeg(), {"Content-Type": "image/jpeg", "X-Live-Players": "2",
                                                                          "Authorization": "Bearer " + STREAM})[0] for _ in range(4)]
        self.assertEqual(codes, [204] * 4, "8 frames a second are the frames'")
        self.page.drive.cfg["drive_state_per_second"] = 4
        codes = [self.http("GET", "/api/v1/live/drive/state?open=1", headers={"Authorization": "Bearer " + STREAM})[0] for _ in range(6)]
        self.assertIn(429, codes, "the pulls have their own limit")

    def test_lv15_a_refusal_for_this_address_comes_before_the_puzzle_is_spent(self):
        self.assertEqual(self.claim("robot-a")[0], 201)
        c = self.http("GET", "/api/v1/challenge")[2]
        self.assertEqual(self.claim("robot-b", challenge=c)[2]["error"], "one-each")
        self.page.drive.cut(); self.page.drive.ended.clear(); self.on_air()
        self.assertEqual(self.claim("robot-b", challenge=c)[0], 201, "the refused claim did not spend the puzzle")

    def test_the_page_answers_a_version_and_refuses_a_bad_wait(self):
        code, _, body = self.http("GET", "/api/v1/live/drive/state?open=1&wait=0.1&since=999", headers={"Authorization": "Bearer " + STREAM})
        self.assertEqual(code, 200)
        self.assertIsInstance(body["version"], int)
        self.assertEqual(self.http("GET", "/api/v1/live/drive/state?open=1&wait=x", headers={"Authorization": "Bearer " + STREAM})[0], 400)

    def test_lv17_release_lets_go_at_once(self):
        _, h, _ = self.claim()
        code, h2, _ = self.http("POST", "/api/v1/live/drive/release", {}, self.cookie(h))
        self.assertEqual(code, 204)
        self.assertIn("Max-Age=0", h2["set-cookie"])
        self.assertEqual(self.on_air()[2]["robots"], {})


if __name__ == "__main__":
    unittest.main()
