"""Wurf-Clip-Klassifikator, Schritt 2: one Kaggle GPU kernel that cuts the candidate clips and
computes frame features (docs/plans/wurf-clip-klassifikator.md).

Per candidate: frames from goal_ms - 6 s to goal_ms + 3 s at 4 fps (37 frames), kept as JPEG
(512 px wide) so that other models can run later without the videos, plus per frame the pooled
features of two frozen ImageNet backbones (torchvision MobileNetV3-Large: global mean and a 3 x 5
grid; EfficientNet-B0: global mean), float16.

    python ml/integration/shot_clip/clips_push.py CANDS.json [--slug handball-shot-clips-0]

Output (/kaggle/working): clips.npz (jpeg bytes per candidate), feats_mnv3.npy, feats_mnv3_grid.npy,
feats_effb0.npy, index.json (candidate order), timing.json.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "kaggle"))
from observe_queue import OWNER, _env  # noqa: E402

RUNNER = r"""
import json, time, os, io
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import numpy as np, cv2

ITEMS = json.loads(__ITEMS__)
STEP_MS, BEFORE_MS, AFTER_MS, WIDTH = 250, 6000, 3000, 512
OFFS = list(range(-BEFORE_MS, AFTER_MS + 1, STEP_MS))
inp = Path("/kaggle/input")
out = Path("/kaggle/working")
t0 = time.time()

def cut(item):
    src = next(inp.rglob(item["file"]))
    cap = cv2.VideoCapture(str(src))
    fps = cap.get(cv2.CAP_PROP_FPS) or item.get("fps") or 25.0
    want = {}
    for ci, g in enumerate(item["goal_ms"]):
        for k, o in enumerate(OFFS):
            f = max(0, round((g + o) / 1000 * fps))
            want.setdefault(f, []).append((ci, k))
    res = [[b""] * len(OFFS) for _ in item["goal_ms"]]
    last = max(want) if want else -1
    f = 0
    while f <= last:
        if not cap.grab():
            break
        if f in want:
            ok, im = cap.retrieve()
            if ok:
                h, w = im.shape[:2]
                im = cv2.resize(im, (WIDTH, round(h * WIDTH / w)), interpolation=cv2.INTER_AREA)
                b = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()
                for ci, k in want[f]:
                    res[ci][k] = b
        f += 1
    # frames past the end: repeat the last one
    for r in res:
        for k in range(len(r)):
            if not r[k] and k:
                r[k] = r[k - 1]
    return item["seg"], res, fps

clips = {}
with ProcessPoolExecutor(4) as ex:
    for seg, res, fps in ex.map(cut, ITEMS):
        clips[seg] = res
        print(seg, len(res), round(time.time() - t0), flush=True)
t_cut = time.time() - t0
order = [(it["seg"], ci) for it in ITEMS for ci in range(len(it["goal_ms"]))]
flat = [clips[s][ci] for s, ci in order]
np.savez(out / "clips.npz", **{f"c{i}": np.array(fr, dtype=object) for i, fr in enumerate(flat)})
(out / "index.json").write_text(json.dumps(order))

import torch, torchvision
from torchvision.models import mobilenet_v3_large, efficientnet_b0, MobileNet_V3_Large_Weights, EfficientNet_B0_Weights
dev = "cuda" if torch.cuda.is_available() else "cpu"
m1 = mobilenet_v3_large(weights=MobileNet_V3_Large_Weights.IMAGENET1K_V2).features.eval().to(dev).half()
m2 = efficientnet_b0(weights=EfficientNet_B0_Weights.IMAGENET1K_V1).features.eval().to(dev).half()
mean = torch.tensor([0.485, 0.456, 0.406], device=dev).view(1, 3, 1, 1)
std = torch.tensor([0.229, 0.224, 0.225], device=dev).view(1, 3, 1, 1)
F1, G1, F2 = [], [], []
t1 = time.time()
with torch.no_grad():
    for fr in flat:
        ims = []
        for b in fr:
            im = cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR) if b else None
            if im is None:
                im = np.zeros((288, 512, 3), np.uint8)
            im = cv2.resize(im, (512, 288))[:, :, ::-1]
            ims.append(im)
        x = torch.from_numpy(np.stack(ims)).to(dev).permute(0, 3, 1, 2).float() / 255
        x = ((x - mean) / std).half()
        a = m1(x)
        F1.append(a.mean((2, 3)).float().cpu().numpy().astype(np.float16))
        G1.append(torch.nn.functional.adaptive_avg_pool2d(a, (3, 5)).float().cpu().numpy().astype(np.float16))
        F2.append(m2(x).mean((2, 3)).float().cpu().numpy().astype(np.float16))
np.save(out / "feats_mnv3.npy", np.stack(F1))
np.save(out / "feats_mnv3_grid.npy", np.stack(G1))
np.save(out / "feats_effb0.npy", np.stack(F2))
(out / "timing.json").write_text(json.dumps({"cut_s": t_cut, "feat_s": time.time() - t1,
    "clips": len(flat), "frames": len(flat) * len(OFFS), "device": dev}))
print("done", t_cut, time.time() - t1, flush=True)
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cands", type=Path)
    ap.add_argument("--slug", default="handball-shot-clips-0")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    recs = json.loads(a.cands.read_text())
    items = [
        {
            "seg": r["seg"],
            "file": r["seg"] + ".mp4",
            "dataset": r["dataset"],
            "goal_ms": [c["goal_ms"] for c in r["candidates"]],
        }
        for r in recs
        if r["candidates"]
    ]
    assert all(i["dataset"] for i in items), "segment without dataset"
    with tempfile.TemporaryDirectory() as tmp:
        kd = Path(tmp)
        (kd / "run.py").write_text(RUNNER.replace("__ITEMS__", repr(json.dumps(items))))
        meta = {
            "id": f"{OWNER}/{a.slug}",
            "title": a.slug.replace("-", " "),
            "code_file": "run.py",
            "language": "python",
            "kernel_type": "script",
            "is_private": True,
            "enable_gpu": True,
            "enable_internet": True,
            "dataset_sources": sorted({f"{OWNER}/{i['dataset']}" for i in items}),
            "competition_sources": [],
            "kernel_sources": [],
        }
        (kd / "kernel-metadata.json").write_text(json.dumps(meta, indent=1))
        print(
            len(items),
            "segments,",
            sum(len(i["goal_ms"]) for i in items),
            "clips,",
            meta["dataset_sources"],
        )
        if a.dry:
            return
        r = subprocess.run(
            ["kaggle", "kernels", "push", "-p", str(kd)],  # noqa: S607
            capture_output=True,
            text=True,
            env=_env(),
            timeout=300,
        )
        print((r.stdout + r.stderr).strip())


if __name__ == "__main__":
    main()
