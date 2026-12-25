#!/usr/bin/env python3
"""The strategist (#138): every few seconds a language model says what the robot does next, and the robot's reflexes do it.

    LLM_URL=http://.../v1 LLM_KEY=... plan.py [--every 6] [--model plan]        beside brain.py --seat; ends with TERM and says what it did

It reads what the player knows (/tmp/seat.json, seat.py), asks the house's gateway (docs/AI-GATEWAY.md) for one order in a few words, and writes it to
/tmp/order. Only an order seat.py accepts is written. A late, broken or refused answer changes nothing: the brain plays on as always, and so it does
with no gateway at all. What the model reads has no name and no chat line of another player in it, so nobody in the game can talk to it."""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import signal
import statistics
import sys
import time
import urllib.error
import urllib.request

import seat

LATE = 4.0          # s: an older answer is about a game that is gone
REST = 30.0         # s without asking after the gateway refused or did not answer
PLACES = 8          # the nearest ones it is told of
SYSTEM = ("You command one player in a Doom deathmatch. Its reflexes aim, shoot and dodge; you choose what it does next. Answer with one JSON object and nothing else: "
          '{"do": "go", "to": "<place>", "seconds": 12} walks to a listed place; {"do": "hunt", "seconds": 12} looks for the foe; '
          '{"do": "hold", "seconds": 5} waits here; {"do": "retreat", "seconds": 8} breaks off and looks for health. '
          "Kills win. Go for a good weapon first (the pistol and the fist are poor), for health below 40, and hunt when strong. seconds is 2 to 30.")


def words(v: dict) -> str:
    """The moment, in as few words as it takes."""
    n = lambda k: "?" if v.get(k) is None else v[k]  # noqa: E731
    seen = v.get("foe_last_seen_s")
    out = [f"health {n('health')}, armour {n('armour')}, weapon {n('weapon')}, ammo {n('ammo')}.",
           "A foe is in sight." if v.get("foe_in_sight") else f"No foe in sight, the last {seen:.0f} s ago." if seen is not None else "No foe seen for long."]
    last = v.get("last_order")
    if last and last.get("do"):
        out.append(f"Your last order, {last['do']}{' ' + last['to'] if last.get('to') else ''}, ended: {last['ended']}.")
    there = [p for p in v.get("places") or [] if "taken_s" not in p][:PLACES]
    out.append("Places (steps to walk): " + (", ".join(f"{p['id']} {p['walk']}" for p in there) or "none") + ".")
    return " ".join(out)


def order(text: str, places: list) -> dict:
    """The order in an answer (a model may put it in a code block), or ValueError."""
    m = re.search(r"\{[^{}]*\}", text)
    if not m:
        raise ValueError("no object in it")
    o = seat.parse(m.group(0), {p["id"]: 0 for p in places})
    return {k: x for k, x in o.items() if x is not None}


class Planner:
    def __init__(self, url: str, key: str, model: str, every: float, say_file: str = "/tmp/seat.json", order_file: str = "/tmp/order", clock=time.monotonic, wall=time.time):
        self.url, self.key, self.model, self.every = url.rstrip("/"), key, model, every
        self.say_file, self.order_file, self.clock, self.wall = say_file, order_file, clock, wall
        self.next, self.took, self.tokens = 0.0, [], [0, 0]
        self.n = {"asked": 0, "ordered": 0, "late": 0, "bad": 0, "refused": 0}
        self.why = ""

    def now(self) -> dict | None:
        """What the player knows, when it is in the game and fresh."""
        try:
            with open(self.say_file, encoding="utf-8") as f:
                v = json.load(f)
        except (OSError, ValueError):
            return None
        return v if self.wall() - v["at"] < 3 and v.get("here") and not v.get("dead") and not v.get("person_plays") else None

    def ask(self, text: str) -> str:
        body = {"model": self.model, "max_tokens": 60, "temperature": 0.2, "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}]}
        req = urllib.request.Request(self.url + "/chat/completions", json.dumps(body).encode(), {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=LATE) as r:
            d = json.loads(r.read(100_000))
        used = d.get("usage") or {}
        self.tokens[0] += int(used.get("prompt_tokens") or 0)
        self.tokens[1] += int(used.get("completion_tokens") or 0)
        return d["choices"][0]["message"]["content"] or ""

    def step(self) -> str | None:
        """One turn: what became of it, or None when it was not time to ask."""
        t = self.clock()
        v = self.now() if t >= self.next else None
        if v is None:
            return None
        self.next = t + self.every
        self.n["asked"] += 1
        how = "refused"
        try:
            text = self.ask(words(v))
            took = self.clock() - t
            self.took.append(took)
            how = "bad"
            o = order(text, v.get("places") or [])
            how = "late" if took > LATE or self.now() is None else "ordered"
            if how == "ordered":
                with open(self.order_file + ".new", "w", encoding="utf-8") as f:
                    json.dump(o, f)
                os.replace(self.order_file + ".new", self.order_file)
        except urllib.error.HTTPError as e:
            self.why, self.next = f"the gateway said {e.code}", t + REST
        except TimeoutError:
            how = "late"
        except (OSError, http.client.HTTPException) as e:
            if isinstance(getattr(e, "reason", None), TimeoutError):
                how = "late"
            else:
                self.why, self.next = "no gateway answered", t + REST
        except (ValueError, LookupError, TypeError, AttributeError):
            how = "bad"
        self.n[how] += 1
        return how

    def told(self) -> str:
        t = sorted(self.took)
        pace = f"; an answer in {statistics.median(t):.1f} s (the longest {t[-1]:.1f})" if t else ""
        return ("plans: " + ", ".join(f"{k} {v}" for k, v in self.n.items()) + pace + f"; {self.tokens[0]} tokens in and {self.tokens[1]} out"
                + (f"; {self.why}" if self.why else ""))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--every", type=float, default=6.0)
    ap.add_argument("--model", default="plan")
    a = ap.parse_args(argv)
    url, key = os.environ.get("LLM_URL", ""), os.environ.get("LLM_KEY", "")
    if not url or not key:
        print("plans: none: the robot has no key to the house's gateway (mesh host llm key <robot>)", flush=True)
        return 0
    p, over = Planner(url, key, a.model, a.every), []
    signal.signal(signal.SIGTERM, lambda *x: over.append(1))
    while not over:
        p.step()
        time.sleep(0.25)
    print(p.told(), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
