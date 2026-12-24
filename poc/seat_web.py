#!/usr/bin/env python3
"""The page of an agent's seat (#210), on this machine only: the player's screen as it moves, and the talk with the agent (seat_agent.py --web).

It listens on 127.0.0.1 and asks for the token of its link. It can show the screen, show the talk, leave a line for the agent, and take the player from it: then the
person plays with their keys and the agent does nothing. No more."""
from __future__ import annotations

import hmac
import http.server
import json
import secrets
import shutil
import struct
import subprocess
import threading
import time

IDLE = 5.0       # s without anybody looking: the screen's stream stops
PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>My agent plays</title>
<link rel="stylesheet" href="/page.css"><main><img id="screen" alt="the player's screen"><section><button id="mode" type="button">I play</button><p id="help" hidden></p><div id="talk" aria-live="polite"></div>
<form id="form"><input id="text" maxlength="500" autocomplete="off" aria-label="Write to your agent" placeholder="play safe and tell me when you kill someone"><button>Send</button></form></section></main>
<script src="/page.js"></script></html>"""
CSS = """body{font:16px system-ui,sans-serif;margin:0;background:#111;color:#eee}main{display:grid;grid-template-columns:minmax(0,2fr) minmax(300px,1fr);height:100vh}
#screen{width:100%;height:100vh;object-fit:contain;image-rendering:pixelated;background:#000}section{display:flex;flex-direction:column;height:100vh;box-sizing:border-box;padding:12px}
#talk{flex:1;overflow:auto}#talk p{margin:.4em 0;overflow-wrap:anywhere}#talk .you{color:#8cf}#talk img{display:block;width:100%;max-width:340px;margin-top:4px}
#mode{font-weight:600}#mode.on{background:#fc3;color:#111}#help{color:#fc3;margin:.5em 0}
form{display:flex;gap:8px;padding-top:8px}input{flex:1;min-width:0;font-size:16px;padding:10px}button{font-size:16px;padding:10px}
@media(max-width:800px){main{display:block;height:auto}#screen{height:auto}section{height:55vh}}"""
JS = """"use strict";const $=(i)=>document.getElementById(i);let key=location.hash.slice(1),old="";
const ask=(p,o={})=>fetch(p,{...o,cache:"no-store",headers:{Authorization:"Bearer "+key}});
async function picture(path,img){const r=await ask(path);if(r.status!==200)return false;const u=URL.createObjectURL(await r.blob());
 await new Promise((ok)=>{img.onload=img.onerror=ok;img.src=u});URL.revokeObjectURL(u);return true}
async function screen(){let ok=false;try{ok=!document.hidden&&await picture("/screen",$("screen"))}catch(_){}setTimeout(screen,ok?0:700)}
async function talk(){try{const r=await ask("/talk"),t=await r.text();if(r.ok&&t!==old){old=t;const d=JSON.parse(t),box=$("talk"),pics=[];show(d.manual);
 box.replaceChildren(...d.talk.slice(-30).map((m)=>{const p=document.createElement("p");p.className=m.who==="you"?"you":"";p.textContent=(m.who==="you"?"You: ":"Agent: ")+m.text;
 if(m.picture){const i=document.createElement("img");i.alt="the player's screen then";p.append(i);pics.push(picture("/picture/"+m.picture,i).catch(()=>{}))}return p}));
 await Promise.all(pics);box.scrollTop=box.scrollHeight}}catch(_){}setTimeout(talk,500)}
$("form").addEventListener("submit",async(e)=>{e.preventDefault();const v=$("text").value.trim();if(v&&(await ask("/talk",{method:"POST",body:JSON.stringify({text:v})})).ok)$("text").value=""});
// a person plays: no Ctrl among the keys, since Ctrl+W would close the tab
const KEYS={KeyW:"forward",ArrowUp:"forward",KeyS:"back",ArrowDown:"back",KeyA:"side-left",KeyD:"side-right",ArrowLeft:"left",ArrowRight:"right",KeyQ:"left",KeyE:"right",
 Space:"fire",KeyF:"use",Enter:"use",ShiftLeft:"run",ShiftRight:"run",Digit1:"weapon-1",Digit2:"weapon-2",Digit3:"weapon-3",Digit4:"weapon-4",Digit5:"weapon-5",Digit6:"weapon-6",Digit7:"weapon-7"};
let manual=false,line=Promise.resolve();const held=new Map();
function show(on){if(on===manual&&$("help").textContent)return;manual=on;held.clear();$("mode").textContent=on?"Give it back to the agent":"I play";$("mode").className=on?"on":"";$("help").hidden=!on;
 $("help").textContent="You play; the agent does nothing. Move: W A S D. Turn: arrows, or Q and E. Fire: space. Use, and come back when dead: F. Run: shift. Weapons: 1 to 7. Click the picture first.";if(on)$("text").blur()}
function send(){const hold=[...new Set(held.values())];line=line.then(()=>ask("/keys",{method:"POST",body:JSON.stringify({hold})})).catch(()=>{});}
const typing=()=>document.activeElement===$("text");
$("screen").tabIndex=0;
addEventListener("keydown",(e)=>{const k=KEYS[e.code];if(!manual||!k||typing()||e.ctrlKey||e.metaKey||e.altKey)return;e.preventDefault();if(!held.has(e.code)){held.set(e.code,k);send()}});
addEventListener("keyup",(e)=>{if(held.delete(e.code)){e.preventDefault();send()}});
addEventListener("blur",()=>{if(held.size){held.clear();send()}});setInterval(()=>{if(manual&&held.size)send()},500);
$("screen").addEventListener("click",()=>$("text").blur());
$("mode").addEventListener("click",async()=>{$("mode").blur();const r=await ask("/mode",{method:"POST",body:JSON.stringify({manual:!manual})});if(r.ok)old=""});
async function begin(){if(key.startsWith("once-")){const r=await ask("/enter",{method:"POST"});if(!r.ok){$("talk").textContent="This link was used already: open the new one in the terminal.";return}
 key=await r.text();history.replaceState(null,"","#"+key)}show(false);screen();talk()}
begin();"""
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
           "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src blob:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"}


class Stream:
    """The latest screen, from one long `seat.py stream` in the player's pod; it runs only while somebody looks."""

    def __init__(self, prefix: list[str], popen=subprocess.Popen):
        self.prefix, self.popen, self.lock, self.shot, self.at, self.asked, self.proc = prefix, popen, threading.Condition(), None, 0.0, 0.0, None

    def latest(self) -> bytes | None:
        """The next one it sends, so each is shown once and as soon as it comes."""
        with self.lock:
            self.asked = time.monotonic()
            if self.proc is None:
                try:
                    self.proc = self.popen([*self.prefix, "python3", "/usr/local/bin/seat.py", "stream"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                except OSError:
                    return None
                threading.Thread(target=self._pump, args=(self.proc,), daemon=True).start()
            self.lock.wait(timeout=1.0)
            return self.shot if time.monotonic() - self.at < 1 else None

    def _pump(self, p) -> None:
        try:
            while time.monotonic() - self.asked < IDLE:
                head = p.stdout.read(4)
                if len(head) < 4:
                    break
                n = struct.unpack(">I", head)[0]
                if n > 2_000_000:
                    break
                shot = p.stdout.read(n)
                if len(shot) < n:
                    break
                with self.lock:
                    self.shot, self.at = shot, time.monotonic()
                    self.lock.notify_all()
        except (OSError, ValueError):
            pass
        for f in (p.stdin, p.stdout):
            try:
                f.close()
            except OSError:
                pass
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
        time.sleep(0.5)          # a game that is not there is not asked for in a tight loop
        with self.lock:
            self.proc = None


class Hand:
    """The person's keys, through one long `seat.py keys` in the player's pod. While it is open the person plays, whoever else gives orders."""

    def __init__(self, prefix: list[str], popen=subprocess.Popen):
        self.prefix, self.popen, self.lock, self.proc = prefix, popen, threading.Lock(), None

    def on(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def take(self) -> bool:
        with self.lock:
            if not self.on():
                try:
                    self.proc = self.popen([*self.prefix, "python3", "/usr/local/bin/seat.py", "keys"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except OSError:
                    self.proc = None
            return self.on()

    def give(self) -> None:
        with self.lock:
            p, self.proc = self.proc, None
            if p is not None:
                try:
                    p.stdin.close()
                    p.wait(3)
                except (OSError, subprocess.TimeoutExpired):
                    p.kill()

    def hold(self, keys: list) -> bool:
        with self.lock:
            if not self.on():
                return False
            try:
                self.proc.stdin.write((json.dumps(keys) + "\n").encode())
                self.proc.stdin.flush()
                return True
            except OSError:
                return False


class Once:
    """The link given to the browser's command line, which every user of the machine can read: it opens the page once, within two minutes."""

    def __init__(self, clock=time.monotonic):
        self.word, self.clock, self.until, self.lock = "once-" + secrets.token_urlsafe(18), clock, clock() + 120, threading.Lock()
        self.used = False

    def use(self, said: str) -> str:
        """"yes" the first time; "again" for the right word a second time: one of the two was not the person; "no"."""
        with self.lock:
            if not hmac.compare_digest(said.encode(), f"Bearer {self.word}".encode()) or self.clock() > self.until and not self.used:
                return "no"
            was, self.used = self.used, True
            return "again" if was else "yes"


class Key:
    """The page's token; it can be changed while it is served."""

    def __init__(self):
        self.now = secrets.token_urlsafe(18)


def handler(stream: Stream, talk, key: Key, hand: Hand, once: Once, again):
    class H(http.server.BaseHTTPRequestHandler):
        def out(self, code: int, body: bytes = b"", ctype: str = "text/plain; charset=utf-8") -> None:
            self.send_response(code)
            for k, v in {**HEADERS, "Content-Type": ctype, "Content-Length": str(len(body))}.items():
                self.send_header(k, v)
            try:
                self.end_headers()
                self.wfile.write(body)
            except ConnectionError:      # the tab was closed
                pass

        def may(self) -> bool:
            port = self.server.server_address[1]
            if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):   # another site's name pointed here
                self.out(403)
                return False
            if self.path in ("/", "/page.css", "/page.js") and self.command == "GET":
                return True
            if self.path == "/enter" and self.command == "POST":
                good = once.use(self.headers.get("Authorization", ""))
                if good == "again":
                    again()
                self.out(200 if good == "yes" else 401, key.now.encode() if good == "yes" else b"")
                return False
            if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), f"Bearer {key.now}".encode()):
                self.out(401)
                return False
            return True

        def do_GET(self) -> None:
            if not self.may():
                return
            fixed = {"/": (PAGE, "text/html"), "/page.css": (CSS, "text/css"), "/page.js": (JS, "text/javascript")}.get(self.path)
            if fixed:
                return self.out(200, fixed[0].encode(), fixed[1] + "; charset=utf-8")
            if self.path == "/talk":
                return self.out(200, json.dumps({"manual": hand.on(), "talk": talk.last()}).encode(), "application/json")
            shot = stream.latest() if self.path == "/screen" else talk.picture(self.path[9:]) if self.path.startswith("/picture/") else None
            return self.out(200, shot, "image/png") if shot else self.out(503 if self.path == "/screen" else 404)

        def do_POST(self) -> None:
            if not self.may():
                return
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n)) if 0 < n <= 4096 else None
            except ValueError:
                body = None
            if not isinstance(body, dict):
                return self.out(400)
            if self.path == "/keys":
                keys = body.get("hold")
                if not isinstance(keys, list) or len(keys) > 12 or not all(isinstance(k, str) and len(k) < 12 for k in keys):
                    return self.out(400)
                return self.out(202 if hand.hold(keys) else 409)
            if self.path == "/mode":
                if not isinstance(body.get("manual"), bool):
                    return self.out(400)
                talk.leave("/manual" if body["manual"] else "/auto")   # the agent's own loop changes it: one place, and it is said in the talk
                return self.out(202)
            text = body.get("text") if self.path == "/talk" else None
            if not isinstance(text, str) or not text.strip():
                return self.out(400)
            talk.leave(text)
            self.out(202)

        def log_message(self, *a) -> None:
            pass
    return H


def serve(prefix: list[str], talk, hand: Hand, stolen=lambda link: None, port: int = 0) -> tuple[str, str]:
    """(the page's link, one that opens it once: for a command line)"""
    once, key = Once(), Key()

    def again() -> None:
        if not told:
            told.append(1)
            key.now = secrets.token_urlsafe(18)
            stolen(page + key.now)
    told: list = []
    web = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler(Stream(prefix), talk, key, hand, once, again))
    web.daemon_threads = True
    threading.Thread(target=web.serve_forever, daemon=True).start()
    page = f"http://127.0.0.1:{web.server_address[1]}/#"
    return page + key.now, page + once.word


def browse(link: str) -> None:
    """The browser, when there is one; the link is on the terminal anyway."""
    opener = shutil.which("xdg-open") or shutil.which("open")
    if opener:
        try:
            subprocess.Popen([opener, link], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            pass
