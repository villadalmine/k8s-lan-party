#!/usr/bin/env python3
"""The page of an agent's seat (#210), on this machine only: the player's screen as it moves, and the talk with the agent (seat_agent.py --web).

It listens on 127.0.0.1 and asks for the token of its link. It can show the screen, show the talk and leave a line for the agent; no more."""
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
<link rel="stylesheet" href="/page.css"><main><img id="screen" alt="the player's screen"><section><div id="talk" aria-live="polite"></div>
<form id="form"><input id="text" maxlength="500" autocomplete="off" autofocus aria-label="Write to your agent" placeholder="play safe and tell me when you kill someone"><button>Send</button></form></section></main>
<script src="/page.js"></script></html>"""
CSS = """body{font:16px system-ui,sans-serif;margin:0;background:#111;color:#eee}main{display:grid;grid-template-columns:minmax(0,2fr) minmax(300px,1fr);height:100vh}
#screen{width:100%;height:100vh;object-fit:contain;image-rendering:pixelated;background:#000}section{display:flex;flex-direction:column;height:100vh;box-sizing:border-box;padding:12px}
#talk{flex:1;overflow:auto}#talk p{margin:.4em 0;overflow-wrap:anywhere}#talk .you{color:#8cf}#talk img{display:block;width:100%;max-width:340px;margin-top:4px}
form{display:flex;gap:8px;padding-top:8px}input{flex:1;min-width:0;font-size:16px;padding:10px}button{font-size:16px;padding:10px}
@media(max-width:800px){main{display:block;height:auto}#screen{height:auto}section{height:55vh}}"""
JS = """"use strict";const $=(i)=>document.getElementById(i),key=location.hash.slice(1);let old="";
const ask=(p,o={})=>fetch(p,{...o,cache:"no-store",headers:{Authorization:"Bearer "+key}});
async function picture(path,img){const r=await ask(path);if(r.status!==200)return false;const u=URL.createObjectURL(await r.blob());
 await new Promise((ok)=>{img.onload=img.onerror=ok;img.src=u});URL.revokeObjectURL(u);return true}
async function screen(){let ok=false;try{ok=!document.hidden&&await picture("/screen",$("screen"))}catch(_){}setTimeout(screen,ok?90:700)}
async function talk(){try{const r=await ask("/talk"),t=await r.text();if(r.ok&&t!==old){old=t;const box=$("talk"),pics=[];
 box.replaceChildren(...JSON.parse(t).slice(-30).map((m)=>{const p=document.createElement("p");p.className=m.who==="you"?"you":"";p.textContent=(m.who==="you"?"You: ":"Agent: ")+m.text;
 if(m.picture){const i=document.createElement("img");i.alt="the player's screen then";p.append(i);pics.push(picture("/picture/"+m.picture,i).catch(()=>{}))}return p}));
 await Promise.all(pics);box.scrollTop=box.scrollHeight}}catch(_){}setTimeout(talk,1000)}
$("form").addEventListener("submit",async(e)=>{e.preventDefault();const v=$("text").value.trim();if(v&&(await ask("/talk",{method:"POST",body:JSON.stringify({text:v})})).ok)$("text").value=""});
screen();talk();"""
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
           "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src blob:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"}


class Stream:
    """The latest screen, from one long `seat.py stream` in the player's pod; it runs only while somebody looks."""

    def __init__(self, prefix: list[str], popen=subprocess.Popen):
        self.prefix, self.popen, self.lock, self.shot, self.at, self.asked, self.proc = prefix, popen, threading.Lock(), None, 0.0, 0.0, None

    def latest(self) -> bytes | None:
        with self.lock:
            self.asked = time.monotonic()
            if self.proc is None:
                try:
                    self.proc = self.popen([*self.prefix, "python3", "/usr/local/bin/seat.py", "stream"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                except OSError:
                    return None
                threading.Thread(target=self._pump, args=(self.proc,), daemon=True).start()
            return self.shot if time.monotonic() - self.at < 2 else None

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
                self.shot, self.at = shot, time.monotonic()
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


def handler(stream: Stream, talk, token: str):
    class H(http.server.BaseHTTPRequestHandler):
        def out(self, code: int, body: bytes = b"", ctype: str = "text/plain; charset=utf-8") -> None:
            self.send_response(code)
            for k, v in {**HEADERS, "Content-Type": ctype, "Content-Length": str(len(body))}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def may(self) -> bool:
            port = self.server.server_address[1]
            if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):   # another site's name pointed here
                self.out(403)
                return False
            if self.path in ("/", "/page.css", "/page.js") and self.command == "GET":
                return True
            if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), f"Bearer {token}".encode()):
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
                return self.out(200, json.dumps(talk.last()).encode(), "application/json")
            shot = stream.latest() if self.path == "/screen" else talk.picture(self.path[9:]) if self.path.startswith("/picture/") else None
            return self.out(200, shot, "image/png") if shot else self.out(503 if self.path == "/screen" else 404)

        def do_POST(self) -> None:
            if not self.may():
                return
            try:
                n = int(self.headers.get("Content-Length") or 0)
                text = json.loads(self.rfile.read(n))["text"] if 0 < n <= 4096 and self.path == "/talk" else None
            except (ValueError, LookupError, TypeError):
                text = None
            if not isinstance(text, str) or not text.strip():
                return self.out(400)
            talk.leave(text)
            self.out(202)

        def log_message(self, *a) -> None:
            pass
    return H


def serve(prefix: list[str], talk, port: int = 0) -> str:
    token = secrets.token_urlsafe(18)
    web = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler(Stream(prefix), talk, token))
    web.daemon_threads = True
    threading.Thread(target=web.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{web.server_address[1]}/#{token}"


def browse(link: str) -> None:
    """The browser, when there is one; the link is on the terminal anyway."""
    opener = shutil.which("xdg-open") or shutil.which("open")
    if opener:
        try:
            subprocess.Popen([opener, link], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            pass
