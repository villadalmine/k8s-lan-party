#!/usr/bin/env python3
"""Trains the detector (#134) from pairs of pictures (replay.py) and writes it as ONNX. On a CPU; needs torch, numpy and onnx, which no pod
has: the pods only run the result.

  train.py <pairs dir> <detector.onnx> [--epochs 16] [--held MAP15-5,MAP07-1]

A match held out is never trained on: its pictures measure the detector. A small fully convolutional net: the view at 320 x 168 in, and for
each cell of 4 x 4 pixels a score a kind and the box around it (the way of CenterNet: a thing is the peak at its middle)."""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
import time
import zlib
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

sys.path.insert(0, str(Path(__file__).resolve().parent))
from detector import KINDS, keep, measure, peaks  # noqa: E402

W, H, CELL = 320, 168, 4
SMALL = 5   # pixels: a thing with fewer in sight is not asked for


def pairs(f: Path):
    d, o = f.read_bytes(), 0
    while o < len(d):
        two = []
        for _ in range(2):
            n = struct.unpack_from("<I", d, o)[0]
            two.append(np.frombuffer(zlib.decompress(d[o + 4:o + 4 + n]), np.uint8))
            o += 4 + n
        yield two[0].reshape(H, W, 3), two[1].reshape(H, W)


def boxes(kinds: np.ndarray) -> list:
    """(kind, x0, y0, x1, y1) of every thing in a painted view: the pixels of one kind that touch, or nearly (a post in front cuts one in two)."""
    out = []
    for k in np.unique(kinds):
        if k == 0:
            continue
        left = {(int(y), int(x)) for y, x in zip(*np.nonzero(kinds == k))}
        while left:
            todo, group = [left.pop()], []
            while todo:
                y, x = todo.pop()
                group.append((y, x))
                for dy in (-2, -1, 0, 1, 2):
                    for dx in (-2, -1, 0, 1, 2):
                        q = y + dy, x + dx
                        if q in left:
                            left.remove(q)
                            todo.append(q)
            if len(group) >= SMALL:
                ys, xs = [g[0] for g in group], [g[1] for g in group]
                out.append((int(k) - 1, min(xs), min(ys), max(xs) + 1, max(ys) + 1))
    return out


class Net(nn.Module):
    def __init__(self, c: int = 28):
        super().__init__()

        def conv(a, b, stride=1, groups=1, k=3):
            return nn.Sequential(nn.Conv2d(a, b, k, stride, k // 2, groups=groups, bias=False), nn.BatchNorm2d(b), nn.ReLU(inplace=True))

        def block(a, b, stride=1):   # a convolution a channel, then one across them: a tenth of the work of a full one
            return nn.Sequential(conv(a, a, stride, a), conv(a, b, k=1))
        self.a = nn.Sequential(conv(3, c, 2), block(c, 2 * c, 2), block(2 * c, 2 * c))
        self.b = nn.Sequential(block(2 * c, 4 * c, 2), block(4 * c, 4 * c), block(4 * c, 4 * c))
        self.c = nn.Sequential(block(4 * c, 6 * c, 2), block(6 * c, 6 * c), block(6 * c, 6 * c))
        self.cb, self.ba = conv(6 * c, 4 * c, k=1), conv(4 * c, 2 * c, k=1)
        self.mb, self.ma = block(4 * c, 4 * c), block(2 * c, 2 * c)
        self.score, self.box = nn.Conv2d(2 * c, len(KINDS), 1), nn.Conv2d(2 * c, 4, 1)
        nn.init.constant_(self.score.bias, -4.0)

    def forward(self, x):
        """x: bytes, (n, 168, 320, 3). Scores 0 to 1, and the box's sides as distances from the cell's middle, in pixels."""
        x = x.permute(0, 3, 1, 2).float() / 255 - 0.3
        a = self.a(x)
        b = self.b(a)
        c = self.c(b)
        b = self.mb(b + F.interpolate(self.cb(c), size=(H // 8, W // 8), mode="nearest"))
        a = self.ma(a + F.interpolate(self.ba(b), size=(H // 4, W // 4), mode="nearest"))
        return torch.sigmoid(self.score(a)), torch.exp(self.box(a).clamp(-3, 6))


def target(bs: list) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    heat, box, there = np.zeros((len(KINDS), H // CELL, W // CELL), np.float32), np.zeros((4, H // CELL, W // CELL), np.float32), np.zeros((H // CELL, W // CELL), np.float32)
    ys, xs = np.mgrid[0:H // CELL, 0:W // CELL]
    for k, x0, y0, x1, y1 in sorted(bs, key=lambda b: -(b[3] - b[1]) * (b[4] - b[2])):   # the smaller last: it is in front or it is far
        cx, cy = min((x0 + x1) / 2 / CELL, W // CELL - 0.01), min((y0 + y1) / 2 / CELL, H // CELL - 0.01)
        i, j = int(cx), int(cy)
        sx, sy = max(0.6, (x1 - x0) / CELL / 6), max(0.6, (y1 - y0) / CELL / 6)
        g = np.exp(-((xs - i) ** 2 / (2 * sx * sx) + (ys - j) ** 2 / (2 * sy * sy)))
        heat[k] = np.maximum(heat[k], g)
        near = (abs(xs - i) <= 1) & (abs(ys - j) <= 1)
        mx, my = (xs + 0.5) * CELL, (ys + 0.5) * CELL
        for n, v in enumerate((mx - x0, my - y0, x1 - mx, y1 - my)):
            box[n][near] = np.maximum(v, 0.2)[near]
        there[near] = 1
    return heat, box, there


def loss(score, box, heat, want, there):
    p = score.clamp(1e-5, 1 - 1e-5)
    peak = heat >= 0.999
    more = p.new_ones(p.shape[1])
    more[0] = 2.0   # a player missed costs the robot more than an item missed
    pos = -(torch.log(p) * (1 - p) ** 2 * more[None, :, None, None])[peak].sum()
    neg = -(torch.log(1 - p) * p ** 2 * (1 - heat) ** 4)[~peak].sum()
    n = peak.sum().clamp(min=1)
    size = (torch.abs(torch.log(box) - torch.log(want.clamp(min=0.2))) * there[:, None]).sum() / there.sum().clamp(min=1)
    return (pos + neg) / n + size


def sample(rng, things: list, names: list) -> list:
    """36 of the pictures held out, by chance: 24 with a player on them, 12 with none, so that seeing one that is not there counts too."""
    some = [], []
    for k in rng.permutation(len(names)):
        some[not any(b[0] == 0 for b in things[k])].append(names[k])
    return some[0][:24] + some[1][:12]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pairs", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--epochs", type=int, default=16)
    ap.add_argument("--held", default="MAP15-5,MAP07-1")
    ap.add_argument("--sample", type=Path, help="write a few of the held-out pictures here, with what is on them: detector.py check reads them")
    ap.add_argument("--least", type=float, default=0.4, help="the score from which a robot believes it")
    ap.add_argument("--seed", type=int, default=134)
    ap.add_argument("--width", type=int, default=28, help="channels of the first layer: the net's size")
    ap.add_argument("--share", type=float, default=0.5, help="the part of the pictures an epoch takes, those with a player three times as often")
    a = ap.parse_args(argv)
    torch.manual_seed(a.seed)
    rng = np.random.default_rng(a.seed)
    held, X, B, group = a.held.split(","), [], [], []
    for f in sorted(a.pairs.glob("*.pairs")):
        for view, kinds in pairs(f):
            X.append(view)
            B.append(boxes(kinds))
            group.append(next((h for h in held if f.name.startswith(h + "-")), ""))
    train = np.array([i for i, g in enumerate(group) if not g])
    print(f"{len(X)} pictures, {len(train)} to learn from; things: " + ", ".join(f"{n} {sum(b[0] == k for bs in B for b in bs)}" for k, n in enumerate(KINDS)), flush=True)
    net, size, each = Net(a.width), 24, int(len(train) * a.share)
    odds = np.array([3.0 if any(b[0] == 0 for b in B[i]) else 1.0 for i in train])
    odds /= odds.sum()
    total = a.epochs * (each // size)
    opt = torch.optim.AdamW(net.parameters(), 2e-3, weight_decay=1e-4)
    plan = torch.optim.lr_scheduler.OneCycleLR(opt, 4e-3, total_steps=total)
    for e in range(a.epochs):
        net.train()
        t, sum_ = time.time(), 0.0
        order = rng.choice(train, each, replace=False, p=odds)
        for s in range(0, len(order) - size + 1, size):
            xs, hs, ws, ts = [], [], [], []
            for i in order[s:s + size]:
                x, bs = X[i], B[i]
                if rng.random() < 0.5:   # seen in a mirror
                    x, bs = x[:, ::-1], [(k, W - x1, y0, W - x0, y1) for k, x0, y0, x1, y1 in bs]
                if rng.random() < 0.5:   # lighter or darker, a tint
                    x = np.clip(x * rng.uniform(0.6, 1.5) * rng.uniform(0.85, 1.15, 3), 0, 255).astype(np.uint8)
                h, w, th = target(bs)
                xs.append(x.copy()), hs.append(h), ws.append(w), ts.append(th)
            v = loss(*net(torch.from_numpy(np.stack(xs))), *(torch.from_numpy(np.stack(q)) for q in (hs, ws, ts)))
            opt.zero_grad()
            v.backward()
            nn.utils.clip_grad_norm_(net.parameters(), 5.0)
            opt.step()
            plan.step()
            sum_ += v.item()
        print(f"epoch {e + 1}: loss {sum_ / max(1, len(order) // size):.3f}, {time.time() - t:.0f} s", flush=True)
    net.eval()
    report = {"least": a.least, "seed": a.seed, "width": a.width, "share": a.share, "epochs": a.epochs, "pictures": len(train), "parameters": sum(p.numel() for p in net.parameters()), "held": {}}
    with torch.no_grad():
        for h in held:
            mine = [i for i, g in enumerate(group) if g == h]
            seen = []
            for s in range(0, len(mine), 32):
                sc, bx = net(torch.from_numpy(np.stack([X[i] for i in mine[s:s + 32]])))
                seen += [peaks(np, p, q, 0.1) for p, q in zip(sc.numpy(), bx.numpy())]
            report["held"][h] = {"pictures": len(mine)} | {str(t): measure(seen, [[(KINDS[b[0]], *b[1:]) for b in B[i]] for i in mine], t) for t in (0.2, 0.3, 0.4, 0.5)}
    torch.onnx.export(net, (torch.zeros(1, H, W, 3, dtype=torch.uint8),), str(a.out), input_names=["view"], output_names=["score", "box"], opset_version=17, dynamo=False)
    if a.sample:
        mine = [i for i, g in enumerate(group) if g and B[i]]
        keep(a.sample, [(X[i].tobytes(), [(KINDS[b[0]], *b[1:]) for b in B[i]]) for i in sample(rng, [B[i] for i in mine], mine)])
    report["sha256"] = hashlib.sha256(a.out.read_bytes()).hexdigest()
    a.out.with_suffix(".json").write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
