"""Diagnose (nach der Messung, nicht Teil der Regel): LOGO-AUC der Clip-Merkmale auf den
beschrifteten Dev-Kandidaten, mit und ohne Spiele desselben Heimteams im Training.

    python ml/integration/shot_clip/auc_diag.py CANDS.json KERNEL_OUT_DIR
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from sklearn.metrics import roc_auc_score

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evaluate as ev


def main() -> None:
    cands, kout = Path(sys.argv[1]), Path(sys.argv[2])
    recs = json.loads(cands.read_text())
    order = json.loads((kout / "index.json").read_text())
    pos = {tuple(o): i for i, o in enumerate(order)}
    rows = [(r, ci, c) for r in recs for ci, c in enumerate(r["candidates"])]
    y = np.array([-1 if c["label"] is None else c["label"] for *_, c in rows])
    game = np.array([r["game"] for r, _, _ in rows])
    home = np.array([r["home"] for r, _, _ in rows])
    dev = np.array([r["dev"] for r, _, _ in rows])
    score = np.array([c["score"] for *_, c in rows])
    idx = [pos[(r["seg"], ci)] for r, ci, _ in rows]
    labelled = dev & (y >= 0)
    for name in ("mnv3", "effb0", "mnv3_grid"):
        feats = np.asarray(np.load(kout / f"feats_{name}.npy", mmap_mode="r")[idx], np.float32)
        if feats.ndim == 5:
            feats = feats.reshape(len(feats), feats.shape[1], -1)
        xs = ev.pool(feats)
        for same_home in (False, True):
            p = np.full(len(y), np.nan)
            for g in np.unique(game[dev]):
                te = game == g
                tr = ~te & (y >= 0)
                if not same_home:
                    tr &= home != home[te][0]
                p[te] = ev.head().fit(xs[tr], y[tr]).predict_proba(xs[te])[:, 1]
            auc = roc_auc_score(y[labelled], p[labelled])
            print(name, "same home allowed" if same_home else "home out", round(auc, 3))
    print("candidate score", round(roc_auc_score(y[labelled], score[labelled]), 3))


if __name__ == "__main__":
    main()
