#!/usr/bin/env python3
"""Is this client in the game as a player? (#191) `joined.py <name> [log]`: exit 0 once the server said that THIS client joined.

The server names a client its own way (Odamex 12.3.0, server/src/sv_main.cpp SV_SetupUserInfo): 15 characters, and a number (2, 3...) that
eats into them while the name is held, by an old session or by somebody else. The client's log says which name it got: "<name> has
connected." before the server's welcome. Another player's lines may be there too, so only a name that could be this one's counts, the
exact one first."""
import sys

WELCOME, CONNECTED, JOINED = "Welcome to Odamex", " has connected.", " joined the game"


def could_be(shown: str, name: str) -> bool:
    """`shown` is `name` as the server may write it."""
    return shown == name[:15] or any(shown == name[:15 - len(n)] + n for n in map(str, range(2, 66)))


def joined(log: str, name: str) -> bool:
    lines = log.splitlines()
    end = lines.index(WELCOME) if WELCOME in lines else len(lines)
    shown = [x[:-len(CONNECTED)] for x in lines[:end] if x.endswith(CONNECTED)]
    mine = [x for x in shown if could_be(x, name)]
    if not mine:
        return False
    me = name[:15] if name[:15] in mine else mine[-1]
    return any(x.startswith(me + JOINED) for x in lines)


if __name__ == "__main__":
    try:
        with open(sys.argv[2] if len(sys.argv) > 2 else "/tmp/.odamex/odamex.log", errors="replace") as f:
            sys.exit(0 if joined(f.read(), sys.argv[1]) else 1)
    except OSError:
        sys.exit(1)
