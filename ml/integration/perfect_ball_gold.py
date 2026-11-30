"""Upper bound «perfect ball» on gold v1 (dev, 42 clips of 8 s, ball points every 3rd frame and on
fast passages, state free / held): how much of the ball holder (the product's possession and
shot chain, `ballpossession.holder`) is lost to the ball net, and how good the holder step is with
a perfect ball.

Per clip the product's observation pass (`observe.observe`: YOLOX-S people every 3rd frame, ball
net on every --ball-every frame, 3 as the CPU app) and the product's ball path (`ballpossession.ball_path_v2`). Then, on every
detection frame that has a gold point:
- path: the net path within 12 px of the gold point (all / held / free);
- holder with the gold ball: `holder(gold, boxes)` (the upper bound of the holder step);
- holder with the net ball: `holder(path, boxes)`, and whether it is the same person box as with
  the gold ball (the share of holder decisions the ball net gets right).
On held points the holder should be a person: «found» = holder not None. On free points the
holder should be None (a loose ball or a pass): «quiet» = holder None.

Fixed before running (30.11.); for a decision where the next GPU hours go (ball net or the steps
after it), not for choosing a model.

    uv run --project packages/vision python ml/integration/perfect_ball_gold.py CLIPS_DIR \
        --detector yolox_s.onnx --ball NET.onnx[,NET2.onnx] [--width 960] [--out R.json]
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path

import numpy as np

from handball_vision import observe as ob
from handball_vision.ballnet import BallNet
from handball_vision.ballpossession import ball_path_v2, holder
from handball_vision.detection import YoloxDetector

ROOT = Path(__file__).resolve().parents[2]
GOLD = ROOT / "ml/gold/data/gold_ball_v1.json"
USABLE = ("sure", "confirmed", "track", "owner", "check")
R = 12.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", type=Path)
    ap.add_argument("--detector", type=Path, required=True)
    ap.add_argument("--ball", required=True)
    ap.add_argument("--width", type=int, default=960)
    ap.add_argument("--ball-every", type=int, default=3, help="as the CPU app (HB_BALL_EVERY=3)")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    gold = json.loads(GOLD.read_text())["clips"]
    det = YoloxDetector(a.detector, threads=4)
    net = BallNet([Path(p) for p in a.ball.split(",")], width=a.width, threads=4)
    rows = []  # (clip, frame, state, path_hit, h_gold, h_net, has_point)
    secs = video_s = 0.0
    for cid in sorted(gold):
        g = gold[cid]
        video = a.clips / f"{cid}.mp4"
        if not video.exists():
            continue
        t0 = time.perf_counter()
        obs = ob.observe(video, det, detect_every=3, ball_net=net, ball_every=a.ball_every)
        secs += time.perf_counter() - t0
        video_s += g["frames"] / g["fps"]
        first, path, _conf = ball_path_v2(obs, obs.ball_cands) if obs.ball_cands else (0, [], [])
        net_at = {first + k: q for k, q in enumerate(path) if q is not None}
        people = {fo.index: fo.people for fo in obs.frames}
        for lab in g["labels"]:
            if lab["tier"] not in USABLE or lab["x"] is None or lab["frame"] not in people:
                continue
            f = lab["frame"]
            boxes = [(i, d.x1, d.y1, d.x2, d.y2) for i, d in enumerate(people[f])]
            gb = (lab["x"], lab["y"])
            nb = net_at.get(f)
            hit = nb is not None and math.dist(nb, gb) <= R
            hg = holder(gb, boxes)
            hn = holder(nb, boxes) if nb is not None else None
            rows.append((cid, f, lab["state"], hit, hg, hn, nb is not None))
        print(cid, len(rows), flush=True)

    def share(xs: list[bool]) -> float | None:
        return round(float(np.mean(xs)), 3) if xs else None

    res: dict[str, object] = {
        "width": a.width,
        "ball": a.ball,
        "ball_every": a.ball_every,
        "points": len(rows),
        "observe_s_per_video_min": round(60 * secs / max(video_s, 1e-9), 1),
    }
    for st in ("all", "held", "free"):
        sel = [r for r in rows if st == "all" or r[2] == st]
        res[st] = {
            "n": len(sel),
            "net_path_within_12px": share([r[3] for r in sel]),
            "net_path_has_point": share([r[6] for r in sel]),
            "holder_found_gold_ball": share([r[4] is not None for r in sel]),
            "holder_found_net_ball": share([r[5] is not None for r in sel]),
            "net_holder_same_as_gold": share([r[4] == r[5] for r in sel]),
        }
    held = [r for r in rows if r[2] == "held" and r[4] is not None]
    res["held_with_gold_holder"] = {
        "n": len(held),
        "net_finds_same_holder": share([r[5] == r[4] for r in held]),
        "net_path_hit_then_same": share([r[5] == r[4] for r in held if r[3]]),
        "net_path_miss_then_same": share([r[5] == r[4] for r in held if not r[3]]),
    }
    text = json.dumps(res, indent=1)
    print(text)
    if a.out:
        a.out.write_text(text + "\n")


if __name__ == "__main__":
    main()
