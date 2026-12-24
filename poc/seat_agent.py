#!/usr/bin/env python3
"""An agent that plays and talks with its person (#210): write to it in the terminal while it plays, and it answers, obeys and shows its kills.

    export OPENROUTER_API_KEY=...        never on the command line; --key-file reads it from a file
    seat_agent.py [--web] --exec "edge-mesh kubectl exec -i doom-client --" [--model tencent/hy4-flash] [--url https://openrouter.ai/api/v1]

    you> play safe and tell me when you find a plasma rifle
    /photo a picture now    /cost what it spent    /quit leave the seat (the player plays on by itself)
    /manual you play, with your keys in the page of --web: the agent does nothing, and nothing is asked of the model    /auto it plays again

Any service that speaks OpenAI's chat API with tools will do (a LiteLLM too). It asks the model every few seconds, at once when you write, and stops
asking at --max-usd. It has seat_mcp.py's two verbs over the player and no others. Standard library only."""
from __future__ import annotations

import argparse
import http.client
import json
import os
import queue
import shlex
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import seat_mcp
import seat_talk
import seat_web

EVERY = 4.0       # s between two questions to the model when nothing happens
SYSTEM = (seat_mcp.HOW + " You play for a person, who writes to you while you play: follow what they ask (it stays in force until they change it), and win. You need "
          "health and a good weapon; time standing still is lost. Always answer with the tool `play`. Fill `say` only when the person just wrote or something they asked "
          "to be told happened: one or two short sentences, in their language, true to what your player knows; otherwise leave it out. You know your own frags only: never say anybody else's score, or who is winning.")
PLAY = [{"type": "function", "function": {"name": "play", "description": seat_mcp.TOOLS[1]["description"], "parameters": {
    "type": "object", "required": ["do", "seconds"], "properties": {**seat_mcp.TOOLS[1]["inputSchema"]["properties"],
                                                                    "say": {"type": "string", "description": "to your person, only when there is something to say"}}}}}]


# what the game itself says happened, in the person's language (LANG)
WORDS = {"en": {"bye": "bye", "yours": "You play: I do nothing until /auto.", "mine": "I play again.", "yourkill": "You killed one! {n} in this match",
               "youdied": "They killed you: F brings you back.", "nokey": "I have no key for the model: only /manual.", "nohand": "I cannot reach the player's keys now.",
               "kill": "I killed one! {n} in this match", "gone": "I killed one! (its picture is gone)", "died": "They killed me; I am coming back.", "now": "My screen now"},
         "es": {"bye": "chau", "yours": "Jugás vos: yo no hago nada hasta /auto.", "mine": "Vuelvo a jugar yo.", "yourkill": "¡Mataste a uno! Van {n} en esta partida",
               "youdied": "Te mataron: con F volvés.", "nokey": "No tengo clave para el modelo: solo /manual.", "nohand": "Ahora no llego a las teclas del jugador.",
               "kill": "¡Maté a uno! Van {n} en esta partida", "gone": "¡Maté a uno! (la foto ya no está)", "died": "Me mataron; ya vuelvo.", "now": "Mi pantalla ahora"}}
W = WORDS["es" if os.environ.get("LC_ALL", os.environ.get("LANG", "")).startswith("es") else "en"]


class Model:
    def __init__(self, url: str, name: str, key: str):
        self.url, self.name, self.key, self.spent = url.rstrip("/"), name, key, 0.0
        self.asks, self.answers, self.costs, self.priced = 0, 0, 0, True      # priced: the service says what each answer cost (OpenRouter does)

    def ask(self, messages: list) -> dict:
        body = {"model": self.name, "messages": messages, "tools": PLAY, "tool_choice": "required", "max_tokens": 400, "temperature": 0.2}
        if "openrouter.ai" in self.url:
            body |= {"reasoning": {"enabled": False}, "usage": {"include": True}, "provider": {"sort": "latency"}}
        req = urllib.request.Request(self.url + "/chat/completions", json.dumps(body).encode(), {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"})
        self.asks += 1            # before it goes out: one that is never answered may cost too
        self.priced = self.costs > 0 or self.answers == 0 and self.asks < 5
        try:
            with urllib.request.urlopen(req, timeout=12) as r:
                d = json.load(r)
            cost = (d.get("usage") or {}).get("cost")
            if d.get("choices"):
                self.answers += 1
                self.costs += cost is not None
                self.priced = self.costs > 0      # it said a cost once: it is a service that does
            self.spent += float(cost or 0)
            a = json.loads(d["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"])
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"the model's service answered {e.code}") from None
        except (OSError, http.client.HTTPException, ValueError, LookupError, TypeError, AttributeError) as e:
            raise RuntimeError(f"no order from the model ({type(e).__name__})") from None
        if not isinstance(a, dict):
            raise RuntimeError("no order from the model")
        return a


def account(model: Model) -> str:
    """What this session spent, and what the key has, when the service tells (OpenRouter does)."""
    out = f"{model.spent:.4f} USD in this session" if model.priced else f"{model.asks} questions in this session; the service does not say what they cost"
    if "openrouter.ai" in model.url:
        try:
            with urllib.request.urlopen(urllib.request.Request(model.url + "/key", headers={"Authorization": f"Bearer {model.key}"}), timeout=8) as r:
                d = json.load(r)["data"]
            out += f"; the key: {float(d['usage']):.4f} USD" + (f" of {d['limit']:g}" if d.get("limit") else "")
        except (OSError, http.client.HTTPException, ValueError, LookupError, TypeError, AttributeError):
            pass
    return out


class Player:
    """The loop: look, ask, order; what the person wrote goes first."""

    def __init__(self, seat, model, tell, show, max_usd: float = 0.25, max_asks: int = 600, clock=time.monotonic):
        self.seat, self.model, self.tell, self.show, self.max_usd, self.clock = seat, model, tell, show, max_usd, clock
        self.max_asks, self.fails, self.deaf, self.warned = max_asks, 0, "", False
        self.talk: list = []        # the last lines between the person and the agent
        self.manual = False         # a person plays: nothing is asked and nothing ordered
        self.asked, self.pictures, self.dead, self.broke, self.trouble = -1e9, None, False, False, ""

    def once(self, wrote: list[str]) -> None:
        for w in wrote:
            self.talk = (self.talk + [("person", w[:500])])[-12:]
        try:
            v = self.seat.look()
        except (RuntimeError, ValueError) as e:
            if wrote or str(e) != self.trouble:
                self.tell(f"(no game now: {e})")
            self.trouble = str(e)
            return
        self.trouble = ""
        self.news(v)
        if self.manual:
            if wrote:
                self.tell(W["yours"])
            return
        busy = v.get("order") and self.clock() - self.asked < EVERY
        if not wrote and (v.get("dead") or busy or self.clock() - self.asked < 1):
            return
        if not wrote and self.fails and self.clock() - self.asked < min(30, 2 ** self.fails):
            return      # the service fails: asked less and less often
        if not self.model.priced and not self.warned:
            self.warned = True
            self.tell(f"(this service does not say what an answer costs, so --max-usd cannot stop me: I stop after {self.max_asks} questions, --max-asks)")
        if not self.model.priced and self.model.asks >= self.max_asks:
            if not self.broke or wrote:
                self.tell(f"(I asked the model {self.model.asks} times, my limit: the player plays on by itself. --max-asks raises it)")
            self.broke = True
            return
        if self.model.spent >= self.max_usd:
            if not self.broke or wrote:
                self.tell(f"(I spent {self.model.spent:.3f} USD, my limit: the player plays on by itself. --max-usd raises it)")
            self.broke = True
            return
        self.asked = self.clock()
        chat = "\n".join(f"{who}: {what}" for who, what in self.talk) or "(nothing yet)"
        now = "The person JUST wrote: answer in `say`." if wrote else "The person wrote nothing new."
        try:
            a = self.model.ask([{"role": "system", "content": SYSTEM}, {"role": "user", "content": f"Your talk with the person:\n{chat}\n{now}\n\nYour player:\n" + json.dumps(v)}])
        except RuntimeError as e:
            self.fails += 1
            if wrote:
                self.tell(f"({e}: write it again)")
            elif self.fails > 1 and str(e) != self.deaf:      # one failure is passing; from the second on the person must know
                self.tell(f"({e}: I give no orders now, the player plays on by itself; I go on trying)")
                self.deaf = str(e)
            return
        self.fails, self.deaf = 0, ""
        say = a.pop("say", None)
        if isinstance(say, str) and say.strip():
            say = " ".join(say.split())[:400]
            self.talk = (self.talk + [("you", say)])[-12:]
            self.tell(say)
        try:
            self.seat.order(a)
        except RuntimeError:
            pass    # not an order, or the game ended: the player plays on by itself

    def news(self, v: dict) -> None:
        """What the game itself says happened: never the model's word."""
        ids = [p["id"] for p in v.get("pictures", [])]
        if self.pictures is not None:
            for n in [i for i in ids if i not in self.pictures]:
                try:
                    b64, path = self.seat.picture(n)
                    self.show(W["yourkill" if self.manual else "kill"].format(n=v.get("frags")), b64, path)
                except (RuntimeError, ValueError, OSError):
                    self.tell(W["gone"])
        self.pictures = ids
        if v.get("dead") and not self.dead:
            self.tell(W["youdied" if self.manual else "died"])
        self.dead = bool(v.get("dead"))


def inline(b64: str) -> str:
    """The picture drawn in the terminal itself (kitty's graphics protocol: Ghostty, kitty, WezTerm)."""
    parts = [b64[i:i + 4096] for i in range(0, len(b64), 4096)]
    return "".join(f"\x1b_G{'a=T,f=100,q=2,' if i == 0 else ''}m={int(i < len(parts) - 1)};{p}\x1b\\" for i, p in enumerate(parts)) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exec", default="edge-mesh kubectl exec -i doom-client --")
    ap.add_argument("--model", default="tencent/hy4-flash")
    ap.add_argument("--url", default="https://openrouter.ai/api/v1")
    ap.add_argument("--key-file", type=Path)
    ap.add_argument("--manual", action="store_true", help="begin with you playing, in the page; no key for a model is needed")
    ap.add_argument("--web", action="store_true", help="also a page on this machine: the screen as it moves, and the talk; it opens in the browser")
    ap.add_argument("--max-usd", type=float, default=0.25)
    ap.add_argument("--max-asks", type=int, default=600, help="with a service that does not say what an answer costs")
    ap.add_argument("--pictures", default=os.path.expanduser(seat_talk.FOLDER))
    a = ap.parse_args()
    a.web = a.web or a.manual
    key = a.key_file.read_text().strip() if a.key_file else os.environ.get("OPENROUTER_API_KEY", "")
    if not key and not a.manual:
        print("no key: export OPENROUTER_API_KEY, or --key-file", file=sys.stderr)
        return 2
    draws = sys.stdout.isatty() and any(x in (os.environ.get("TERM", "") + os.environ.get("TERM_PROGRAM", "")).lower() for x in ("ghostty", "kitty", "wezterm"))
    talk = seat_talk.Talk(a.pictures)
    if talk.alive():         # another agent talks there: this one has its own folder, or each would take the other's messages
        a.pictures = f"{a.pictures.rstrip('/')}-{os.getpid()}"
        talk = seat_talk.Talk(a.pictures)
    talk.start()

    def beats() -> None:      # not in the loop: one slow answer there would look like an agent that is gone
        while not ended.wait(5):
            talk.beat()
    ended = threading.Event()
    threading.Thread(target=beats, daemon=True).start()

    def tell(s: str, picture: str = "") -> None:
        print(f"\r{time.strftime('%H:%M:%S')} agent> {s}" + (f"  [{picture}]" if picture else ""), flush=True)
        talk.say("agent", s, picture)

    def show(s: str, b64: str, path: str) -> None:
        tell(s, path)
        if draws:
            print(inline(b64), flush=True)
    seat = seat_mcp.Seat(shlex.split(a.exec), folder=a.pictures)
    player, lines = Player(seat, Model(a.url, a.model, key), tell, show, a.max_usd, a.max_asks), queue.Queue()

    def read() -> None:
        for line in sys.stdin:
            lines.put(line.strip())
        lines.put("/quit")
    threading.Thread(target=read, daemon=True).start()
    hand = seat_web.Hand(shlex.split(a.exec))
    if a.manual:
        lines.put("/manual")
    if a.web:
        def stolen(new: str) -> None:
            print(f"\rThe browser's link was opened twice: somebody else may have read it. That page is closed; the new link: {new}", flush=True)
        link, once = seat_web.serve(shlex.split(a.exec), talk, hand, stolen)
        print(f"The match in your browser: {link}", flush=True)
        seat_web.browse(once)
    tell(("" if a.manual else f"I play with {a.model}. Write to me; ") + "/photo, /cost, /manual, /auto, /quit.")
    try:
        while True:
            wrote = []
            try:
                wrote.append(lines.get(timeout=0.6))
                while True:
                    wrote.append(lines.get_nowait())
            except queue.Empty:
                pass
            for w in talk.inbox():
                print(f"\r{time.strftime('%H:%M:%S')} you (page)> {w}", flush=True)
                wrote.append(w)
            for w in wrote:
                if w and w != "/quit":
                    talk.say("you", w)
            if "/photo" in wrote:
                try:
                    show(W["now"], *seat.picture("now"))
                except (RuntimeError, ValueError, OSError) as e:
                    tell(f"(no picture: {e})")
            if "/cost" in wrote:
                tell(account(player.model))
            for w in wrote:
                if w == "/manual" and not player.manual:
                    player.manual = hand.take()
                    tell(W["yours" if player.manual else "nohand"])
                elif w == "/auto" and player.manual:
                    if key:
                        hand.give()
                        player.manual = False
                    tell(W["mine" if key else "nokey"])
            if player.manual and not hand.on():      # the channel broke: opened again, the player is still the person's
                hand.take()
            if "/quit" in wrote:
                break
            player.once([w for w in wrote if w and not w.startswith("/")])
    except KeyboardInterrupt:
        pass
    hand.give()
    ended.set()
    talk.stop()
    tell(f"{W['bye']}: {account(player.model)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
