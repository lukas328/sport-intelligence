"""Wurf-Clip-Klassifikator, Versuch 2: X3D-S fine-tuned on player crops, with the candidate's
motion score in the head; leave-one-game-out in one Kaggle GPU kernel
(docs/plans/wurf-clip-klassifikator.md, «Versuch 2»).

    python ml/integration/shot_clip/x3d_push.py CANDS_WITH_CROPS.json [--slug handball-shot-x3d-0]

Input: the JPEG clips of kernel `handball-shot-clips-0`. Output (/kaggle/working/preds.json):
per dev test game the threshold and the probability of every candidate of that game; the metrics
are computed by `evaluate.py --preds`.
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

CLIPS_KERNEL = "handball-shot-clips-0"

RUNNER = r"""
import json, os, subprocess, sys, time
from pathlib import Path
import numpy as np, cv2

META = json.loads(__META__)
SMOKE = int(os.environ.get("SMOKE", "0"))
inp = Path(os.environ.get("CLIPS_DIR", "/kaggle/input/__CLIPS__"))
if not (inp / "clips.npz").exists():
    inp = next(Path("/kaggle/input").rglob("clips.npz")).parent
out = Path(os.environ.get("OUT_DIR", "/kaggle/working"))
FRAMES = list(range(8, 33, 2))  # of the 37 clip frames (-6 s .. +3 s, 4 fps): -4 s .. +2 s at 2 fps
SIZE, WIDE = 182, 218  # model input; stored width with room for the +-10 % shift
EPOCHS, BATCH, LR_BODY, LR_HEAD, INNER = 8, 16, 1e-4, 1e-3, 3
KEEP = 0.97
if SMOKE:
    EPOCHS, INNER = 1, 2
t0 = time.time()

try:
    import pytorchvideo  # noqa
except ImportError:
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pytorchvideo"], check=False)
import torch, torch.nn as nn

index = {tuple(o): i for i, o in enumerate(json.loads((inp / "index.json").read_text()))}
z = np.load(inp / "clips.npz", allow_pickle=True)
N = len(META)
clips = np.zeros((N, len(FRAMES), SIZE, WIDE, 3), np.uint8)
for n, m in enumerate(META):
    fr = z[f"c{index[(m['seg'], m['ci'])]}"]
    for k, f in enumerate(FRAMES):
        im = cv2.imdecode(np.frombuffer(fr[f], np.uint8), cv2.IMREAD_COLOR) if fr[f] else None
        if im is None:
            continue
        h, w = im.shape[:2]
        cw = min(w, round(h * WIDE / SIZE))
        x0 = int(np.clip(m["crop_x"] * w - cw / 2, 0, w - cw))
        clips[n, k] = cv2.resize(im[:, x0:x0 + cw], (WIDE, SIZE), interpolation=cv2.INTER_AREA)[:, :, ::-1]
print("clips decoded", clips.shape, round(time.time() - t0), flush=True)

y = np.array([m["label"] if m["label"] is not None else -1 for m in META])
game = np.array([m["game"] for m in META])
home = np.array([m["home"] for m in META])
score = np.array([m["score"] for m in META], np.float32)
rate2 = np.array([m["rate"] == 2 for m in META], np.float32)
dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
MEAN, STD = 0.45, 0.225


def backbone():
    try:
        from pytorchvideo.models.hub import x3d_s
        m = x3d_s(pretrained=True)
        m.blocks[5].proj = nn.Identity()
        m.blocks[5].activation = None
        train = [m.blocks[4], m.blocks[5]]
        return m, 2048, train, "x3d_s"
    except Exception as exc:  # the rule's fallback
        print("x3d_s not loadable, S3D:", exc, flush=True)
        from torchvision.models.video import s3d, S3D_Weights
        m = s3d(weights=S3D_Weights.KINETICS400_V1)
        m.classifier = nn.Identity()
        f = m.features
        train = [f[-2], f[-1], m.avgpool]
        return m, 1024, train, "s3d"


class Net(nn.Module):
    def __init__(self):
        super().__init__()
        self.body, d, self.trainable, self.kind = backbone()
        for p in self.body.parameters():
            p.requires_grad = False
        for b in self.trainable:
            for p in b.parameters():
                p.requires_grad = True
        self.head = nn.Linear(d + 2, 1)

    def forward(self, x, extra):
        f = self.body(x)
        if f.ndim > 2:
            f = f.flatten(1)
        return self.head(torch.cat([f, extra], 1)).squeeze(1)

    def train(self, mode=True):
        super().train(mode)
        if mode:  # frozen stages keep their batch-norm statistics
            self.body.eval()
            for b in self.trainable:
                b.train()
        return self


def batch(idx, s_mu, s_sd, aug, rng):
    xs = []
    for i in idx:
        c = clips[i]
        off = rng.integers(0, WIDE - SIZE + 1) if aug else (WIDE - SIZE) // 2
        c = c[:, :, off:off + SIZE]
        if aug and rng.random() < 0.5:
            c = c[:, :, ::-1]
        xs.append(c)
    x = torch.from_numpy(np.ascontiguousarray(np.stack(xs))).to(dev)
    x = (x.permute(0, 4, 1, 2, 3).float() / 255 - MEAN) / STD
    e = torch.from_numpy(np.stack([(score[idx] - s_mu) / s_sd, rate2[idx]], 1)).to(dev)
    return x, e


def fit(tr):
    torch.manual_seed(0)
    rng = np.random.default_rng(0)
    net = Net().to(dev)
    body = [p for b in net.trainable for p in b.parameters()]
    opt = torch.optim.AdamW([{"params": body, "lr": LR_BODY},
                             {"params": net.head.parameters(), "lr": LR_HEAD}])
    yt = y[tr]
    pw = torch.tensor((yt == 0).sum() / max(1, (yt == 1).sum()), device=dev)
    loss_fn = nn.BCEWithLogitsLoss(pos_weight=pw)
    s_mu, s_sd = float(score[tr].mean()), float(score[tr].std() + 1e-6)
    scaler = torch.amp.GradScaler(enabled=dev.type == "cuda")
    net.train()
    for ep in range(EPOCHS):
        perm = rng.permutation(tr)
        if SMOKE:
            perm = perm[:2 * BATCH]
        for k in range(0, len(perm), BATCH):
            idx = perm[k:k + BATCH]
            x, e = batch(idx, s_mu, s_sd, True, rng)
            with torch.autocast(dev.type, enabled=dev.type == "cuda"):
                loss = loss_fn(net(x, e).float(), torch.from_numpy(y[idx].astype(np.float32)).to(dev))
            opt.zero_grad()
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
    net.eval()
    return net, s_mu, s_sd


def predict(model, idx):
    net, s_mu, s_sd = model
    ps = []
    with torch.no_grad():
        for k in range(0, len(idx), 32):
            x, e = batch(idx[k:k + 32], s_mu, s_sd, False, None)
            with torch.autocast(dev.type, enabled=dev.type == "cuda"):
                ps.append(torch.sigmoid(net(x, e).float()).cpu().numpy())
    return np.concatenate(ps) if ps else np.zeros(0)


def threshold(tr):
    ug = np.unique(game[tr])
    folds = np.array_split(np.random.default_rng(0).permutation(ug), INNER)
    pos = []
    for fg in folds:
        te = tr[np.isin(game[tr], fg)]
        fit_on = tr[~np.isin(game[tr], fg)]
        if len(np.unique(y[fit_on])) < 2:
            continue
        p = predict(fit(fit_on), te)
        pos += list(p[y[te] == 1])
    return float(np.quantile(pos, 1 - KEEP))


dev_games = sorted({m["game"] for m in META if m["dev"]})
if SMOKE:
    dev_games = dev_games[:1]
res = {}
for g in dev_games:
    h = home[game == g][0]
    tr = np.flatnonzero((game != g) & (home != h) & (y >= 0))
    te = np.flatnonzero(game == g)
    model = fit(tr)
    p = predict(model, te)
    thr = threshold(tr)
    res[g] = {"thr": thr, "train": int(len(tr)), "kind": model[0].kind,
              "probs": {f"{META[i]['seg']}|{META[i]['ci']}": float(q) for i, q in zip(te, p)}}
    (out / "preds.json").write_text(json.dumps(res))
    print(g, len(tr), round(thr, 3), round(time.time() - t0), flush=True)
print("done", round(time.time() - t0), flush=True)
"""


def meta(recs: list[dict]) -> list[dict]:
    return [
        {
            "seg": r["seg"],
            "ci": ci,
            "game": r["game"],
            "home": r["home"],
            "dev": bool(r["dev"] and r["marks"]),
            "label": c["label"],
            "score": c["score"],
            "rate": c["rate"],
            "crop_x": c["crop_x"],
        }
        for r in recs
        for ci, c in enumerate(r["candidates"])
    ]


def runner(recs: list[dict]) -> str:
    return RUNNER.replace("__META__", repr(json.dumps(meta(recs)))).replace(
        "__CLIPS__", CLIPS_KERNEL
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cands", type=Path)
    ap.add_argument("--slug", default="handball-shot-x3d-0")
    ap.add_argument("--write", type=Path, help="only write the kernel script here (smoke test)")
    a = ap.parse_args()
    code = runner(json.loads(a.cands.read_text()))
    if a.write:
        a.write.write_text(code)
        return
    with tempfile.TemporaryDirectory() as tmp:
        kd = Path(tmp)
        (kd / "run.py").write_text(code)
        meta_json = {
            "id": f"{OWNER}/{a.slug}",
            "title": a.slug.replace("-", " "),
            "code_file": "run.py",
            "language": "python",
            "kernel_type": "script",
            "is_private": True,
            "enable_gpu": True,
            "enable_internet": True,
            "dataset_sources": [],
            "competition_sources": [],
            "kernel_sources": [f"{OWNER}/{CLIPS_KERNEL}"],
        }
        (kd / "kernel-metadata.json").write_text(json.dumps(meta_json, indent=1))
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
