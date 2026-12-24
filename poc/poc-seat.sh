#!/usr/bin/env bash
# make poc-seat (issue #210): an agent's seat on this machine, with no cluster and no model: poc/seat-try.sh starts the match, an order goes over
# MCP, a person's keys go through the page, and nothing is left at the end. Needs podman or docker; builds the game's image the first time.
set -u
. "$(dirname "$0")/lib.sh"
mkdir -p "$STATE"; : >"$LOG"
W="$STATE/seat"; rm -rf "$W"; mkdir -p "$W"
E=$(command -v podman || command -v docker) || { echo "it needs podman or docker"; echo "RESULT FAIL (no engine)"; exit 1; }
cat >"$W/probe.py" <<'PY'
import json, math, sys, time, urllib.error, urllib.request
sys.path.insert(0, sys.argv[1]); import seat_mcp; sys.stdout.reconfigure(line_buffering=True)
what, link, eng = sys.argv[2], open(sys.argv[3]).read().strip(), sys.argv[4]
base, key = link.split("/#")
def ask(path, body=None, token=key):
    r = urllib.request.Request(base + path, None if body is None else json.dumps(body).encode(), {"Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(r, timeout=5) as a: return a.status, a.read()
    except urllib.error.HTTPError as e: return e.code, b""
def until(f, s):
    end = time.time() + s
    while time.time() < end:
        if f(): return True
        time.sleep(0.5)
    return False
me, other = (seat_mcp.Seat([eng, "exec", "-i", n]) for n in ("seat-try-me", "seat-try-2"))
def alive():      # dead: use brings the player back, as a person would
    while me.look()["dead"]:
        ask("/keys", {"hold": ["use"]}); time.sleep(0.2); ask("/keys", {"hold": []}); time.sleep(1)
    return me.look()
def moved(hold, s):      # looks all along: who died and came back by the server's rule is alive at both ends, somewhere else
    a = was = alive()["here"]
    died, at, end = False, time.time(), time.time() + s
    while time.time() < end:
        ask("/keys", {"hold": hold}); v = me.look(); now = time.time()
        died, was, at = died or v["dead"] or math.dist(was[:2], v["here"][:2]) > 100 + 700 * (now - at), v["here"], now   # no player runs that fast
        time.sleep(0.1)
    ask("/keys", {"hold": []}); time.sleep(0.8)
    b = me.look()
    died = died or b["dead"] or math.dist(was[:2], b["here"][:2]) > 100 + 700 * (time.time() - at)
    print(hold, a, b["here"], "died" if died else "")
    return None if died else (math.dist(a[:2], b["here"][:2]), abs((b["here"][2] - a[2] + 180) % 360 - 180))
def some(f):      # killed in the middle: again
    for _ in range(5):
        r = f()
        if r is not None: return r
    sys.exit("killed five times in a row")
if what == "token": ok = ask("/screen", token="x")[0] == 401 and ask("/talk", token="x")[0] == 401 and ask("/keys", {"hold": []}, token="x")[0] == 401
elif what == "screen": ok = until(lambda: ask("/screen")[1][:4] == b"\x89PNG", 20)
elif what == "order":
    def go():
        v = other.look()
        if v["dead"] or not v["places"]: time.sleep(1); return None
        p = min((p for p in v["places"] if "taken_s" not in p), key=lambda p: abs(p["walk"] - 700))
        print(other.order({"do": "go", "to": p["id"], "seconds": 30})["order"], p)
        end = time.time() + 30
        while time.time() < end:
            v = other.look()
            if v["dead"]: return None
            q = next((q for q in v["places"] if q["id"] == p["id"]), p)
            if q["walk"] < max(100, p["walk"] / 3) or "taken_s" in q: print("there", q); return True
            print(v["here"], v["doing"], q["walk"], v["order"] and v["order"]["left"]); time.sleep(1)
        print("not there", q); return False
    ok = some(go)
elif what == "refused":
    ok = False
    try: other.order({"do": "exec", "to": "sh", "seconds": 5})
    except RuntimeError as e: ok = True; print(e)
elif what == "still": ok = until(lambda: me.look()["person_plays"], 20) and some(lambda: moved([], 4)) < (40, 2)
elif what == "keys": ok = some(lambda: moved(["right"], 1.5))[1] > 20 and max(some(lambda: moved([k], 1.5))[0] for k in ("forward", "back", "side-left", "side-right")) > 60
elif what == "back":
    ask("/mode", {"manual": False}); ok = until(lambda: b"only /manual" in ask("/talk")[1] or b"solo /manual" in ask("/talk")[1], 15)
sys.exit(0 if ok else 1)
PY
probe() { python3 "$W/probe.py" "$POC" "$1" "$W/link" "$E"; }
begins() { # no key for a model anywhere: --manual needs none
  mkfifo "$W/in"; ( cd "$W" && exec env -u OPENROUTER_API_KEY PATH="$W/bin:$PATH" SEATS=1 "$POC/seat-try.sh" 10 --manual --pictures "$W/pictures" <"$W/in" >"$W/out" 2>&1 ) & MATCH=$!
  exec 9>"$W/in"; wait_for 90 grep -q '^The match in your browser' "$W/out" || { cat "$W/out"; return 1; }
  sed -n 's/^The match in your browser: //p' "$W/out" >"$W/link"
}
mkdir "$W/bin"; printf '#!/bin/sh\nexit 0\n' >"$W/bin/xdg-open"; chmod +x "$W/bin/xdg-open"     # no browser in a test
left() { "$E" ps -a --format '{{.Names}}' | grep -E '^seat-try(-rival|-me|-[0-9])?$'; }
ends() { echo /quit >&9; exec 9>&-; wait_for 60 gone; }
gone() { ! kill -0 "$MATCH" 2>/dev/null && [ -z "$(left)" ]; }
[ -z "$(left)" ] || { echo "a match of seat-try.sh is on in this machine: end it first"; echo "RESULT FAIL (busy)"; exit 1; }
step AS01 "one command, with no key for a model: a server, a rival, a player and one more seat, and the page's link" eval '"$POC/doom/build.sh" && begins'
step AS02 "the page answers nothing without its link's token: no screen, no talk, no keys" probe token
step AS03 "the page shows the player's screen" probe screen
step AS04 "an order over MCP, go to a thing on the map: the second player gets there by itself" probe order
step AS05 "what is not an order is refused" probe refused
step AS06 "a person has the first player: with no key pressed it stands still" probe still
step AS07 "their keys turn it and move it" probe keys
step AS08 "with no key for a model the agent does not take it back, and says so; /quit ends everything and leaves no container" eval 'probe back && ends'
[ -z "$(left)" ] || "$E" rm -f seat-try-rival seat-try-me seat-try-2 seat-try >/dev/null 2>&1
if [ "$FAILS" -eq 0 ]; then echo "RESULT PASS"; else echo "RESULT FAIL ($FAILS), see $LOG"; tail -30 "$LOG"; fi
[ "$FAILS" -eq 0 ]
