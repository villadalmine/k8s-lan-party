"""Drive a house robot from the browser (#122, docs/LIVE-PAGE.md "Drive a robot"): the page's side, in memory only.

The first public write path of the live page, so it is narrow:
- **What can be sent:** a set of keys held now, from a fixed list (DRIVE_KEYS), for one of the house's two robots. Never text, never a
  command, never a player's game, never a cluster verb.
- **Who:** a visitor who solved the page's challenge (one use) gets a session: a random token in a cookie (HttpOnly, Secure,
  SameSite=Strict) that only that browser holds, bound to its address (the page's identity: a stolen cookie from another address is
  refused). One robot per session, one session per address, one session per robot.
- **How long:** a lease (drive_lease_seconds, 3 minutes), renewable only while the visitor is pressing keys, and never past
  drive_max_seconds in all. Panic, the page going offline (the streamer's `offline`) and the operator closing the page cut every session.
- **Rate:** drive_inputs_per_second per session; a held set older than drive_hold_seconds is no keys (a closed tab never leaves a key
  held).
- **The host decides when:** each time the streamer pulls, it says whether driving is open (the house open, the live switch on, no
  panic); a "closed", or no pull for drive_open_seconds, closes it and cuts every session.
- **The way out:** the page never connects to the host. The host's streamer pulls the held sets with its stream token (`GET
  /api/v1/live/drive/state`) and hands them to the robot; without fresh keys the robot plays with its own brain again.

Standard library only, thread-safe (a thread per request); the page keeps only each token's SHA-256.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time

DRIVE_DEFAULTS = {
    "drive_lease_seconds": 180,         # 3 minutes; renewed while active
    "drive_active_seconds": 30,         # a renew is allowed only when a key came within this
    "drive_max_seconds": 600,           # one session's whole life, renewals included
    "drive_hold_seconds": 1.5,          # a held set this old is no keys (the browser repeats it every second while keys are held)
    "drive_inputs_per_second": 20,      # held-set updates a second, per session
    "drive_claims_per_origin_hour": 3,  # sessions an address may start in an hour (each 10 minutes at most)
    "drive_rest_seconds": 120,          # after its session ends, an address waits this long: the robot goes to someone else first
    "drive_idle_seconds": 60,           # a session with no key for this long ends (a closed tab frees the robot in a minute)
    "drive_state_per_second": 4,        # the host's pulls a second (their own budget, never the frames')
    "drive_open_seconds": 15,           # the host said "open" within this, or driving is closed (the streamer asks every second or so)
}

ROBOTS = ("robot-a", "robot-b")         # the house's robots (poc/doom/pod.sh bot a, b); a player is never driven
DRIVE_KEYS = ("up", "down", "left", "right", "fire", "use", "strafe-left", "strafe-right")
COOKIE = "drive"
AT = re.compile(r"([a-z-]{1,20}):([0-9]{1,4}),([0-9]{1,4}),([0-9]{1,3})")   # #177


class DriveRefusal(Exception):
    def __init__(self, status: int, error: str, message: str, retry_after: int | None = None):
        super().__init__(message)
        self.status, self.error, self.message, self.retry_after = status, error, message, retry_after


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Drive:
    def __init__(self, cfg: dict | None = None, clock=time.monotonic):
        self.cfg = {**DRIVE_DEFAULTS, **(cfg or {})}
        self.clock = clock
        self.lock = threading.Lock()
        self.changed = threading.Condition(self.lock)   # #172: the host's long pull wakes on a change, not on a timer
        self.version = 0
        self.sessions: dict[str, dict] = {}   # sha256(token) -> {robot, origin, started, until, last_key, hold, held_at, inputs}
        self.claims: dict[str, list[float]] = {}
        self.open_at: float | None = None      # when the host last said "open"
        self.ended: dict[str, float] = {}      # address -> when its last session ended (drive_rest_seconds)
        self.pulls: list[float] = []

    # --- the visitor ---------------------------------------------------------------------------------------------------
    def check(self, robot, on_air: bool) -> None:
        """Before the challenge is spent: is there something to drive at all."""
        if self.cfg["drive_claims_per_origin_hour"] <= 0:
            raise DriveRefusal(503, "off", "this page does not offer driving")
        if robot not in ROBOTS:
            raise DriveRefusal(400, "bad-robot", f"a robot of the house: {', '.join(ROBOTS)}")
        if not on_air or not self._open(self.clock()):
            raise DriveRefusal(503, "closed", "driving is closed now (the house match is off the air, or the host closed it)")

    def precheck(self, origin: str, robot) -> None:
        """Before the challenge is spent (it is spent once): every refusal claim() would give for this address and robot now."""
        with self.lock:
            now = self.clock()
            self._prune(now)
            self._refuse(origin, robot, now)

    def _refuse(self, origin: str, robot, now: float) -> None:
        mine = [t for t in self.claims.get(origin, []) if now - t < 3600]
        if len(mine) >= self.cfg["drive_claims_per_origin_hour"]:
            raise DriveRefusal(429, "rate", "too many drives from your address this hour", int(min(mine) + 3600 - now) + 1)
        rest = self.ended.get(origin, -1e18) + self.cfg["drive_rest_seconds"] - now
        if rest > 0:
            raise DriveRefusal(429, "rest", "you drove a moment ago: the robots go to someone else first", int(rest) + 1)
        if any(s["origin"] == origin for s in self.sessions.values()):
            raise DriveRefusal(409, "one-each", "your address drives a robot already: one at a time")
        if any(s["robot"] == robot for s in self.sessions.values()):
            raise DriveRefusal(409, "busy", f"{robot} is driven by someone else now; try the other robot or later")

    def claim(self, origin: str, robot, on_air: bool) -> tuple[str, dict]:
        """A new session for `robot` (the caller checked the challenge first). Returns the token (for the cookie) and the status."""
        self.check(robot, on_air)
        now = self.clock()
        with self.lock:
            self._prune(now)
            self._refuse(origin, robot, now)
            mine = [t for t in self.claims.get(origin, []) if now - t < 3600]
            token = secrets.token_hex(32)
            self.sessions[_h(token)] = {"robot": robot, "origin": origin, "started": now, "until": now + self.cfg["drive_lease_seconds"],
                                        "last_key": now, "hold": [], "held_at": 0.0, "inputs": []}
            self.claims[origin] = mine + [now]
            self._bump()   # the host hears of a taken robot now, not at the first key: until then it would play on by itself
            return token, self._status(self.sessions[_h(token)], now)

    def _session(self, token, origin: str, now: float) -> dict:
        if not isinstance(token, str) or len(token) != 64:
            raise DriveRefusal(401, "no-session", "no drive session: start one")
        key = _h(token)
        s = next((v for k, v in self.sessions.items() if hmac.compare_digest(k, key)), None)
        if s is None:
            raise DriveRefusal(401, "no-session", "no drive session, or it ended: start one")
        if s["origin"] != origin:   # a cookie carried to another address is not the browser that started it
            raise DriveRefusal(403, "other-address", "this session belongs to another address")
        return s

    def hold(self, token, origin: str, keys) -> dict:
        """The keys held now (a set, not presses): the whole set each time; [] lets go."""
        if not isinstance(keys, list) or len(keys) > len(DRIVE_KEYS) or any(k not in DRIVE_KEYS for k in keys):
            raise DriveRefusal(400, "bad-keys", f"keys: a list from {', '.join(DRIVE_KEYS)}")
        now = self.clock()
        with self.lock:
            self._prune(now)
            s = self._session(token, origin, now)
            s["inputs"] = [t for t in s["inputs"] if now - t < 1.0]
            if len(s["inputs"]) >= self.cfg["drive_inputs_per_second"]:
                raise DriveRefusal(429, "rate", "too many key updates a second", 1)
            s["inputs"].append(now)
            new = sorted(set(keys))
            if new != s["hold"]:
                self._bump()
            s["hold"], s["held_at"] = new, now
            if keys:
                s["last_key"] = now
            return self._status(s, now)

    def renew(self, token, origin: str) -> dict:
        now = self.clock()
        with self.lock:
            self._prune(now)
            s = self._session(token, origin, now)
            if now - s["last_key"] > self.cfg["drive_active_seconds"]:
                raise DriveRefusal(409, "idle", "no key for a while: the lease is not renewed")
            s["until"] = min(now + self.cfg["drive_lease_seconds"], s["started"] + self.cfg["drive_max_seconds"])
            return self._status(s, now)

    def release(self, token, origin: str) -> None:
        now = self.clock()
        with self.lock:
            s = self._session(token, origin, now)
            self.sessions = {k: v for k, v in self.sessions.items() if v is not s}
            self.ended[origin] = now
            self._bump()

    def status(self, token, origin: str) -> dict:
        now = self.clock()
        with self.lock:
            self._prune(now)
            busy = sorted(s["robot"] for s in self.sessions.values())
            open_ = self._open(now)
            mine = None
            if isinstance(token, str) and len(token) == 64:
                try:
                    mine = self._status(self._session(token, origin, now), now)
                except DriveRefusal:
                    mine = None
            open_ = open_ and self.cfg["drive_claims_per_origin_hour"] > 0
            return {"open": open_, "robots": list(ROBOTS), "busy": busy, "keys": list(DRIVE_KEYS), "session": mine}

    # --- the host ------------------------------------------------------------------------------------------------------
    def at(self, said: str) -> None:
        """#177: where the driven robots are, as the host says on its pull: `robot-a:<across>,<down>,<heading>`, thousandths of the map's
        picture and degrees. Kept for that robot's driver only, a few seconds, and only while someone drives it."""
        new = {}
        for part in said.split(";")[:len(ROBOTS)]:
            m = AT.fullmatch(part)
            if not m or m.group(1) not in ROBOTS or int(m.group(2)) > 1000 or int(m.group(3)) > 1000 or int(m.group(4)) > 359:
                raise DriveRefusal(400, "bad-query", "at is robot:across,down,heading")
            new[m.group(1)] = tuple(int(m.group(i)) for i in (2, 3, 4))
        with self.lock:
            now = self.clock()
            for s in self.sessions.values():
                if s["robot"] in new:
                    s["at"] = (now, *new[s["robot"]])

    def state(self, open_: bool, wait: float = 0, since: int | None = None, with_version: bool = False):
        """The streamer's pull: it says whether driving is open; the answer is what it hands to the robots, each driven robot's keys held
        now (fresh only), nothing about who drives. #172: with `wait` and the `since` version it last saw, the pull is held open until the
        keys change or `wait` seconds pass (at most 10), so a key reaches the host as soon as it is pressed, not at the next poll."""
        with self.lock:
            if wait > 0 and since is not None and since == self.version and open_:
                self.changed.wait(timeout=min(float(wait), 10.0))
            now = self.clock()
            self.pulls = [t for t in self.pulls if now - t < 1.0]
            if len(self.pulls) >= self.cfg["drive_state_per_second"]:
                raise DriveRefusal(429, "rate", "at most %d pulls a second" % self.cfg["drive_state_per_second"], 1)
            self.pulls.append(now)
            self.open_at = now if open_ else None
            if not open_:
                self._end(self.sessions.values(), now)
                self.sessions = {}
            self._prune(now)
            out = {}
            for s in self.sessions.values():
                fresh = now - s["held_at"] <= self.cfg["drive_hold_seconds"]
                out[s["robot"]] = {"hold": s["hold"] if fresh else [], "left": int(s["until"] - now)}
            return (out, self.version) if with_version else out   # the version under the same lock: no change slips between

    def _bump(self) -> None:
        """Under the lock: something the host hands over changed; wake its long pull."""
        self.version += 1
        self.changed.notify_all()

    def _open(self, now: float) -> bool:
        return self.open_at is not None and now - self.open_at <= self.cfg["drive_open_seconds"]

    def cut(self) -> int:
        """Panic, offline, the page closed: every session ends now; the robots go back to their brains."""
        with self.lock:
            n = len(self.sessions)
            self._end(self.sessions.values(), self.clock())
            self.sessions, self.open_at = {}, None
            self._bump()
            return n

    # --- inside ----------------------------------------------------------------------------------------------------------
    def _end(self, sessions, now: float) -> None:
        for s in sessions:
            self.ended[s["origin"]] = now

    def _prune(self, now: float) -> None:
        if not self._open(now):   # the host stopped saying open (it stopped, or lost the page): nobody drives
            self._end(self.sessions.values(), now)
            self.sessions = {}
        gone = {k for k, v in self.sessions.items() if v["until"] <= now or now - v["last_key"] > self.cfg["drive_idle_seconds"]}
        self._end([self.sessions[k] for k in gone], now)
        self.sessions = {k: v for k, v in self.sessions.items() if k not in gone}
        self.ended = {o: t for o, t in self.ended.items() if now - t < self.cfg["drive_rest_seconds"]}
        self.claims = {o: [t for t in ts if now - t < 3600] for o, ts in self.claims.items() if any(now - t < 3600 for t in ts)}

    def _status(self, s: dict, now: float) -> dict:
        return {"robot": s["robot"], "left": int(s["until"] - now), "renewable_until": int(s["started"] + self.cfg["drive_max_seconds"] - now),
                "hold": s["hold"], "at": list(s["at"][1:]) if "at" in s and now - s["at"][0] <= 5 else None}
