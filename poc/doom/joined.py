#!/usr/bin/env python3
"""Is this client in the game as a player? (#191) `joined.py <name> [log]`: exit 0 once the server said that THIS client joined, and
its name in the game on stdout.

The server names a client its own way (Odamex 12.3.0, server/src/sv_main.cpp SV_SetupUserInfo): 15 characters, and a number (2, 3...) that
eats into them while the name is held, by an old session or by somebody else. The client's log says which name it got: the server
announces "<name> has connected." and welcomes that client next, so it is the last one before the welcome. No welcome yet: not in.

`joined.py --gone <file> <host> <port> <name> [log]` (#207): writes <file> and ends once the server does not have this client any more. Odamex
does not notice by itself that its server was replaced by a new one at the same address: it goes on alone in the old game. So the server is
asked who is in, as a launcher does; three answers in a row without this client's name, and it is out. No answer says nothing: the client waits."""
import socket
import struct
import sys
import time

QUERY = struct.pack("<i", 777123)   # Odamex 12.3.0, common/i_net.h LAUNCHER_CHALLENGE

WELCOME, CONNECTED, JOINED = "Welcome to Odamex", " has connected.", " joined the game"


def could_be(shown: str, name: str) -> bool:
    """`shown` is `name` as the server may write it."""
    return shown == name[:15] or any(shown == name[:15 - len(n)] + n for n in map(str, range(2, 66)))


def given(log: str, name: str) -> str:
    """The name the server gave this client, once it let it in, to play or to watch; else ""."""
    lines = log.splitlines()
    if WELCOME not in lines:
        return ""
    shown = [x[:-len(CONNECTED)] for x in lines[:lines.index(WELCOME)] if x.endswith(CONNECTED)]
    return shown[-1] if shown and could_be(shown[-1], name) else ""


def joined(log: str, name: str) -> str:
    """The name the server gave this client, once it joined; else ""."""
    me = given(log, name)
    return me if me and any(x.startswith(me + JOINED) for x in log.splitlines()) else ""


def listed(answer: bytes, name: str) -> bool:
    """Is a client of this very name in the server's answer? Each name there ends in a zero byte, after a byte that is no letter."""
    want = name.encode() + b"\0"
    at = answer.find(want)
    while at > 0 and 32 < answer[at - 1] < 127:
        at = answer.find(want, at + 1)
    return at > 0


def ask(host: str, port: int) -> bytes:
    """The server's answer to a launcher; empty without one. A new local port each time, so no old flow leads it to a server that is gone."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(3)
        try:
            s.sendto(QUERY, (host, port))
            return s.recv(8192)
        except OSError:
            return b""


def wait_gone(host: str, port: int, name: str, log: str, every: float = 10) -> None:
    missed = 0
    while missed < 3:
        time.sleep(every)
        try:
            with open(log, errors="replace") as f:
                me = given(f.read(), name)
        except OSError:
            me = ""
        answer = ask(host, port) if me else b""
        if len(answer) > 4:
            missed = 0 if listed(answer, me) else missed + 1


if __name__ == "__main__":
    if sys.argv[1] == "--gone":
        mark, host, port, who = sys.argv[2:6]
        wait_gone(host, int(port), who, sys.argv[6] if len(sys.argv) > 6 else "/tmp/.odamex/odamex.log")
        open(mark, "w").close()
        sys.exit(0)
    try:
        with open(sys.argv[2] if len(sys.argv) > 2 else "/tmp/.odamex/odamex.log", errors="replace") as f:
            me = joined(f.read(), sys.argv[1])
    except OSError:
        sys.exit(1)
    if me:
        print(me)
    sys.exit(0 if me else 1)
