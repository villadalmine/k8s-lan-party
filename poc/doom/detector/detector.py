"""The detector as a robot runs it (#134): its own screen in, what is on it out: a player, a body, a weapon, an item, a door, each with its
box. The model is a file of the image, checked by its SHA-256 before it is loaded; it runs on the pod's CPU, one thread, with Debian's own
ONNX Runtime. No network, no GPU, and nothing of the server's: the same picture a person sees.

  detector.py check <pictures.xz>     what it finds in pictures it never learned from, against what is on them; and its time per picture"""
from __future__ import annotations

import hashlib
import json
import lzma
import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path

W, H, CELL = 320, 168, 4
KINDS = ("enemy", "body", "weapon", "item", "door")
HERE = Path(__file__).resolve().parent


@contextmanager
def hushed():
    """Debian's ONNX Runtime writes 100 KB of "schema already registered" when it loads a model: not into a robot's log. An exception still tells."""
    sys.stderr.flush()
    keep, null = os.dup(2), os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(null, 2)
        yield
    finally:
        os.dup2(keep, 2)
        os.close(keep), os.close(null)


class Detector:
    def __init__(self, model: Path = HERE / "detector.onnx", least: float | None = None):
        import numpy
        import onnxruntime
        self.np = numpy
        data, card = model.read_bytes(), json.loads(model.with_suffix(".json").read_text())
        if hashlib.sha256(data).hexdigest() != card["sha256"]:
            raise ValueError(f"{model.name} is not the model its card names")
        o = onnxruntime.SessionOptions()
        o.intra_op_num_threads = o.inter_op_num_threads = 1
        with hushed():
            self.net = onnxruntime.InferenceSession(data, o, providers=["CPUExecutionProvider"])
        self.least = card.get("least", 0.4) if least is None else least

    def look(self, frame: bytes) -> list:
        """(kind, score, x0, y0, x1, y1) of everything seen in a frame (rgb24, 320 wide; the status bar is left out), the surest first."""
        np = self.np
        score, box = self.net.run(None, {"view": np.frombuffer(frame, np.uint8, W * H * 3).reshape(1, H, W, 3)})
        return peaks(np, score[0], box[0], self.least)


def peaks(np, score, box, least: float) -> list:
    """A thing is a cell whose score is the highest of its neighbours'."""
    p = np.pad(score, ((0, 0), (1, 1), (1, 1)))
    h, w = score.shape[1:]
    top = np.max([p[:, 1 + dy:1 + dy + h, 1 + dx:1 + dx + w] for dy in (-1, 0, 1) for dx in (-1, 0, 1)], axis=0)
    out = []
    for k, j, i in zip(*np.nonzero((score >= top) & (score >= least))):
        left, up, right, down = (float(v) for v in box[:, j, i])
        x, y = (int(i) + 0.5) * CELL, (int(j) + 0.5) * CELL
        out.append((KINDS[k], float(score[k, j, i]), max(0.0, x - left), max(0.0, y - up), min(W, x + right), min(H, y + down)))
    mine = []
    for d in sorted(out, key=lambda d: -d[1]):   # one thing, one name: what lies on a surer one's place is that one
        if all(overlap(d[2:], m[2:]) < 0.6 for m in mine):
            mine.append(d)
    return mine


def overlap(a, b) -> float:
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return w * h / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - w * h) if w > 0 and h > 0 else 0.0


def right(d, b) -> bool:
    """A detection is right when it overlaps the thing by 0.3 or, for a small one, its middle is within 4 pixels of the thing's."""
    if overlap(d[2:], b[1:]) >= 0.3:
        return True
    return max(b[3] - b[1], b[4] - b[2]) <= 12 and abs((d[2] + d[4] - b[1] - b[3]) / 2) <= 4 and abs((d[3] + d[5] - b[2] - b[4]) / 2) <= 4


REACH = 8   # pixels: how tall a player stands at 1000 units, as far as the brain fights


def measure(seen: list, truth: list, least: float) -> dict:
    """Precision and recall a kind, over many pictures; and of the players in reach, how many are found."""
    out, near, found = {}, 0, 0
    for name in KINDS:
        hit = said = there = 0
        for ds, bs in zip(seen, truth):
            left = [b for b in bs if b[0] == name]
            there += len(left)
            near += sum(name == "enemy" and b[4] - b[2] >= REACH for b in left)
            for d in ds:
                if d[0] == name and d[1] >= least:
                    said += 1
                    m = next((b for b in left if right(d, b)), None)
                    if m:
                        left.remove(m)
                        hit += 1
                        found += name == "enemy" and m[4] - m[2] >= REACH
        out[name] = {"things": there, "precision": round(hit / said, 3) if said else None, "recall": round(hit / there, 3) if there else None}
    out["enemy"]["in_reach"] = round(found / near, 3) if near else None
    return out


def keep(path: Path, pictures: list) -> None:
    """(the view's bytes, [(kind, x0, y0, x1, y1)]) of each picture, in one file."""
    path.write_bytes(lzma.compress(b"".join(json.dumps(things).encode() + b"\n" + view for view, things in pictures), preset=9))


def kept(path: Path) -> list:
    d, at, out = lzma.decompress(path.read_bytes()), 0, []
    while at < len(d):
        end = d.index(b"\n", at)
        out.append((d[end + 1:end + 1 + W * H * 3], [tuple(b) for b in json.loads(d[at:end])]))
        at = end + 1 + W * H * 3
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] != "check":
        print(__doc__, file=sys.stderr)
        return 2
    pictures, eyes = kept(Path(argv[1])), Detector()
    eyes.look(pictures[0][0])
    t = time.process_time()
    seen = [eyes.look(view) for view, _ in pictures]
    ms = (time.process_time() - t) * 1000 / len(pictures)
    print(json.dumps({"pictures": len(pictures), "cpu_ms": round(ms, 1)} | measure(seen, [things for _, things in pictures], eyes.least)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
