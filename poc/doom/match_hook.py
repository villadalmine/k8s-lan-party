"""The match speaks to Agones (#207, docs/AGONES.md): this runs beside the game server, in its pod, and calls Agones's local HTTP API.

    Health      every pass in which the server answers the game's own query (UDP 10666, what a launcher asks). A server that hangs
                keeps its process and its pod "Running", and answers nobody: then no Health, and Agones replaces the match
    Allocated   while a person plays: a Fleet never deletes such a match to update it
    Ready       when nobody but the house's robots plays

Who plays is read from the server's log, which the two containers share. poc/agones.py puts this file's text in the pod's command, so a
change here is a new version of the match. Python of the game's image, standard library only."""
import os
import re
import socket
import struct
import time
import urllib.request

LOG = "/tmp/server.log"
QUERY = struct.pack("<i", 777123)   # Odamex 12.3.0, common/i_net.h LAUNCHER_CHALLENGE
AT = r"\[[\d:]+\] "
IN = re.compile(AT + r"(.+) joined the game\b")
OUT = re.compile(AT + r"(.+?) (?:disconnected\b|timed out\b|was kicked\b|became a spectator\b|has left\b)")
RENAMED = re.compile(AT + r"(.+?) changed \w+ name to (.+)\.$")


def follow(playing: set, line: str) -> None:
    """One line of the server's log. A chat line carries `<CHAT>` after the time, so nothing a player types counts as leaving."""
    line = line.rstrip("\r\n")
    if re.match(AT + "<CHAT>", line):
        return
    if m := IN.match(line):
        playing.add(m[1])
    elif m := RENAMED.match(line):
        if m[1] in playing:
            playing.discard(m[1])
            playing.add(m[2])
    elif m := OUT.match(line):
        playing.discard(m[1])


def whole_lines(log, rest: str) -> tuple[list, str]:
    """What the log has gained, in whole lines, and the piece of one still being written: half a line says nothing, and neither would its
    other half on the next pass."""
    *lines, rest = (rest + log.read()).split("\n")
    return lines, rest


def people(playing: set) -> set:
    return {n for n in playing if not n.startswith("robot-")}   # a robot's name is refused to a player (party.py)


def answers(host: str = "127.0.0.1", port: int = 10666) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(1)
        try:
            s.sendto(QUERY, (host, port))
            return len(s.recv(4096)) > 4
        except OSError:
            return False


def sdk(path: str) -> bool:
    url = f"http://127.0.0.1:{os.environ.get('AGONES_SDK_HTTP_PORT', '9358')}{path}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, b"{}", {"Content-Type": "application/json"}), timeout=2) as r:
            return r.status == 200
    except OSError:
        return False


def main() -> None:
    playing, log, rest, said, was = set(), None, "", None, True
    while True:
        if log is None:
            try:
                log = open(LOG, errors="replace")
            except OSError:
                pass
        if log:
            lines, rest = whole_lines(log, rest)
            for line in lines:
                follow(playing, line)
        up = answers()
        if up:
            sdk("/health")
            want = "/allocate" if people(playing) else "/ready"
            if want != said and sdk(want):
                said = want
                print(time.strftime("%T"), want[1:], len(people(playing)), "playing", flush=True)   # a count, never a name
        if up != was:
            print(time.strftime("%T"), "the server answers" if up else "the server does not answer", flush=True)
            was = up
        time.sleep(2)


if __name__ == "__main__":
    main()
