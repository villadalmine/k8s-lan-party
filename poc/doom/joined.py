#!/usr/bin/env python3
"""Is this client in the game as a player? (#191) `joined.py <name> [log]`: exit 0 once the server said that THIS client joined.

The server names a client its own way (Odamex 12.3.0, server/src/sv_main.cpp SV_SetupUserInfo): 15 characters, and a number (2, 3...) that
eats into them while the name is held, by an old session or by somebody else. The client's log says which name it got: the server
announces "<name> has connected." and welcomes that client next, so it is the last one before the welcome. No welcome yet: not in."""
import sys

WELCOME, CONNECTED, JOINED = "Welcome to Odamex", " has connected.", " joined the game"


def could_be(shown: str, name: str) -> bool:
    """`shown` is `name` as the server may write it."""
    return shown == name[:15] or any(shown == name[:15 - len(n)] + n for n in map(str, range(2, 66)))


def joined(log: str, name: str) -> bool:
    lines = log.splitlines()
    if WELCOME not in lines:
        return False
    shown = [x[:-len(CONNECTED)] for x in lines[:lines.index(WELCOME)] if x.endswith(CONNECTED)]
    return bool(shown) and could_be(shown[-1], name) and any(x.startswith(shown[-1] + JOINED) for x in lines)


if __name__ == "__main__":
    try:
        with open(sys.argv[2] if len(sys.argv) > 2 else "/tmp/.odamex/odamex.log", errors="replace") as f:
            sys.exit(0 if joined(f.read(), sys.argv[1]) else 1)
    except OSError:
        sys.exit(1)
