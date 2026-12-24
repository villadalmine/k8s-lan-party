#!/usr/bin/env python3
"""An agent with no model (#211): it speaks MCP to the command it is given, sends its player to a place and sees it get there.

    seat_probe.py edge-mesh agent mcp      exit 0: the four tools answered, the order was done, a wrong one was refused"""
from __future__ import annotations

import json
import statistics
import subprocess
import sys
import time


class Client:
    def __init__(self, argv: list[str]):
        self.p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.n, self.ms = 0, {}

    def ask(self, method: str, **params) -> dict:
        self.n += 1
        t0 = time.monotonic()
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        line = self.p.stdout.readline()
        if not line:
            sys.exit("the MCP server ended")
        self.ms.setdefault(params.get("name", method), []).append((time.monotonic() - t0) * 1000)
        return json.loads(line)["result"]

    def tool(self, name: str, **args) -> dict:
        r = self.ask("tools/call", name=name, arguments=args)
        r["said"] = r["content"][0]["text"]
        return r

    def look(self) -> dict:
        r = self.tool("look")
        if r.get("isError"):
            sys.exit(f"look: {r['said']}")
        return json.loads(r["said"])


def go(c: Client) -> bool | None:
    """One trip to the thing nearest to 700 units away; None when somebody killed the player on the way."""
    v = c.look()
    if v["dead"] or not v["places"]:
        time.sleep(1)
        return None
    p = min((p for p in v["places"] if "taken_s" not in p), key=lambda p: abs(p["walk"] - 700))
    r = c.tool("order", do="go", to=p["id"], seconds=30)
    if r.get("isError"):
        sys.exit(f"order: {r['said']}")
    print(f"order: go to {p['id']}, {p['walk']} away ({p['side']})", flush=True)
    end = time.monotonic() + 32
    while time.monotonic() < end:
        v = c.look()
        if v["dead"]:
            return None
        last = v.get("last_order") or {}
        q = next((q for q in v["places"] if q["id"] == p["id"]), p)
        if last.get("to") == p["id"] and last.get("ended") == "reached" or "taken_s" in q:
            print(f"there: {p['id']}, now {q['walk']} away; the order ended: {last.get('ended')}", flush=True)
            return True
        time.sleep(0.5)
    print(f"not there: {v['here']}, {q}", flush=True)
    return False


def main() -> int:
    c = Client(sys.argv[1:])
    who = c.ask("initialize", protocolVersion="2025-11-25", capabilities={}, clientInfo={"name": "seat-probe", "version": "0"})["serverInfo"]["name"]
    tools = [t["name"] for t in c.ask("tools/list")["tools"]]
    print(f"{who}: {', '.join(tools)}", flush=True)
    trips = (go(c) for _ in range(5))
    ok = next((t for t in trips if t is not None), False)
    shot = c.tool("picture")
    drawn = [x for x in shot["content"] if x["type"] == "image"]
    print("; ".join(f"{k}: {statistics.median(v):.0f} ms (median of {len(v)})" for k, v in c.ms.items() if k in ("look", "order", "picture")), flush=True)
    bad = c.tool("order", do="exec", to="sh", seconds=5)
    print(f"order: exec: {bad['said']}", flush=True)
    c.p.stdin.close()
    c.p.wait(10)
    return 0 if ok and tools == ["look", "order", "wait", "picture"] and bad.get("isError") and drawn else 1


if __name__ == "__main__":
    sys.exit(main())
