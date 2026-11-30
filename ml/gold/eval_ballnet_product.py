"""The ball net as the product runs it (handball_vision.ballnet.BallNet: ONNX files, fp16 or uint8,
the given input width, the product's frame gap and peak picking, ensembles merged as in the
product), measured on a frozen single-frame label set (default: the validation set ball_val1).
Same numbers as eval_ball_test2.py: top-1 within 12 px of the label (1280 px picture), balls found
and false alarms at 0.3 / 0.5, bootstrap over games. The check that a gain measured with the
PyTorch weights at 1280 px arrives in the product.

    uv run --project packages/vision python ml/gold/eval_ballnet_product.py VIDEOS_DIR \
        NAME=MODEL.onnx[,MODEL2.onnx] [NAME=...] [--width 960] [--labels L.json] [--out R.json]
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
from handball_vision.ballnet import BallNet, frame_gap  # noqa: E402

R_HIT = 12.0


def boot(vals: list[float], games: list[str], n: int = 2000) -> list[float]:
    """95 % interval of the mean, bootstrap over games (as eval_ball_test2.py)."""
    gs = sorted(set(games))
    idx = {g: [i for i, h in enumerate(games) if h == g] for g in gs}
    rng = np.random.default_rng(0)
    out = []
    for _ in range(n):
        pick = [i for g in rng.choice(gs, len(gs)) for i in idx[g]]
        out.append(float(np.mean([vals[i] for i in pick])) if pick else float("nan"))
    return [round(float(v), 3) for v in np.nanpercentile(out, [2.5, 97.5])]


def triplet(video: Path, frame: int, fps: float) -> tuple[list[np.ndarray], float]:
    """The three BGR frames t - g, t, t + g at their native size, and the factor to 1280 px."""
    g = frame_gap(fps)
    cap = cv2.VideoCapture(str(video))
    ims = []
    for f in (frame - g, frame, frame + g):
        cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, f))
        ok, im = cap.read()
        if not ok:
            raise RuntimeError(f"{video} frame {f}")
        ims.append(im)
    cap.release()
    return ims, 1280.0 / ims[0].shape[1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("videos", type=Path)
    ap.add_argument("nets", nargs="+")
    ap.add_argument("--width", type=int, default=960)
    ap.add_argument("--labels", type=Path, default=ROOT / "ml/gold/data/ball_val1_labels.json")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    labels = [
        r for r in json.loads(a.labels.read_text())["labels"] if r["label"] in ("ball", "no_ball")
    ]
    nets = {}
    for spec in a.nets:
        name, files = spec.split("=", 1)
        nets[name] = BallNet([Path(f) for f in files.split(",")], width=a.width)
    preds: dict[str, list[tuple[float, float, float]]] = {k: [] for k in nets}
    for i, r in enumerate(labels):
        ims, to1280 = triplet(a.videos / r["file"], r["frame"], r["fps"])
        for k, net in nets.items():
            top = net.run([ims], k=1)[0][0]
            preds[k].append((top[0] * to1280, top[1] * to1280, top[2]))
        print(
            i,
            r["id"],
            r["label"],
            {k: [round(v, 2) for v in p[-1]] for k, p in preds.items()},
            flush=True,
        )
    balls = [i for i, r in enumerate(labels) if r["label"] == "ball"]
    empty = [i for i, r in enumerate(labels) if r["label"] == "no_ball"]
    games_b = [labels[i]["game"] for i in balls]
    games_e = [labels[i]["game"] for i in empty]
    res: dict[str, object] = {"width": a.width, "balls": len(balls), "no_ball_frames": len(empty)}
    hits: dict[str, list[bool]] = {}
    for k, p in preds.items():
        hit = [math.dist(p[i][:2], (labels[i]["x"], labels[i]["y"])) <= R_HIT for i in balls]
        hits[k] = hit
        out: dict[str, object] = {
            "top1_12px": round(float(np.mean(hit)), 3),
            "top1_12px_ci": boot([float(h) for h in hit], games_b),
        }
        for thr in (0.3, 0.5):
            found = [float(h and p[i][2] >= thr) for h, i in zip(hit, balls, strict=True)]
            fa = [float(p[i][2] >= thr) for i in empty]
            out[f"at_{thr}"] = {
                "found": round(float(np.mean(found)), 3),
                "false_alarm_frames": round(float(np.mean(fa)), 3) if fa else None,
                "false_alarm_ci": boot(fa, games_e) if fa else None,
            }
        res[k] = out
    names = list(preds)
    pairs = [(i, j) for i in range(len(names)) for j in range(i + 1, len(names))]
    for x_, y_ in pairs:
        a_, b_ = hits[names[x_]], hits[names[y_]]
        res[f"{names[x_]} vs {names[y_]}"] = {
            "only_first": int(sum(u and not v for u, v in zip(a_, b_, strict=True))),
            "only_second": int(sum(v and not u for u, v in zip(a_, b_, strict=True))),
        }
    text = json.dumps(res, indent=1)
    print(text)
    if a.out:
        a.out.write_text(text + "\n")


if __name__ == "__main__":
    main()
