#!/usr/bin/env python3
"""The talk between a person and the agent that plays for them (#210), as files in the person's own home, so the terminal and the player's
console page show the same talk. The agent (seat_agent.py) holds the model's key; the page only leaves a line and reads the answers.

    talk.jsonl   what was said, both sides        inbox.jsonl   what the page left for the agent        alive   touched while the agent runs"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

FOLDER = "~/.local/state/doom-seat"
MOST, LINES = 500, 60          # characters of a line; lines shown
PICTURE = re.compile(r"[0-9]{8}-[0-9]{6}-(now|frag-[0-9]{1,6})\.png")


class Talk:
    def __init__(self, folder: str | Path = FOLDER, clock=time.time):
        self.dir, self.clock, self.read = Path(folder).expanduser(), clock, None

    def _add(self, name: str, row: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self.dir / name, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")

    def say(self, who: str, text: str, picture: str = "") -> None:
        self._add("talk.jsonl", {"at": int(self.clock()), "who": who, "text": text[:MOST], "picture": Path(picture).name if picture else ""})

    def last(self) -> list[dict]:
        return self._rows("talk.jsonl")[-LINES:]

    def _rows(self, name: str) -> list[dict]:
        out = []
        try:
            for line in (self.dir / name).read_text(encoding="utf-8", errors="replace").splitlines()[-400:]:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    out.append(row)
        except OSError:
            pass
        return out

    # the page's side
    def leave(self, text: str) -> None:
        self._add("inbox.jsonl", {"at": int(self.clock()), "text": " ".join(text.split())[:MOST]})

    def alive(self) -> bool:
        try:
            return self.clock() - (self.dir / "alive").stat().st_mtime < 20
        except OSError:
            return False

    def picture(self, name: str) -> bytes | None:
        if not PICTURE.fullmatch(name):
            return None
        try:
            return (self.dir / name).read_bytes()
        except OSError:
            return None

    # the agent's side
    def start(self) -> None:
        """A new session: the talk begins again, and nothing left for an agent that is gone is obeyed."""
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        for n in ("talk.jsonl", "inbox.jsonl"):
            (self.dir / n).unlink(missing_ok=True)
        self.read = 0
        self.beat()

    def beat(self) -> None:
        (self.dir / "alive").touch(mode=0o600)

    def stop(self) -> None:
        (self.dir / "alive").unlink(missing_ok=True)

    def inbox(self) -> list[str]:
        """What the page left since the last time."""
        try:
            with open(self.dir / "inbox.jsonl", "rb") as f:
                f.seek(self.read or 0)
                new = f.read(65536)
        except OSError:
            return []
        new = new[:new.rfind(b"\n") + 1]
        self.read = (self.read or 0) + len(new)
        out = []
        for line in new.splitlines():
            try:
                out.append(str(json.loads(line)["text"])[:MOST])
            except (ValueError, LookupError, TypeError):
                continue
        return [x for x in out if x]
