"""Wurf-Clip-Klassifikator, Schritt 3: leave-one-game-out on the allowed dev games, decision rule
of docs/plans/wurf-clip-klassifikator.md.

    python ml/integration/shot_clip/evaluate.py CANDS.json KERNEL_OUT_DIR [--feats mnv3] [--out R.json]

Per test game: the head (standardised temporal pooling of the frame features, L2 logistic
regression) is trained on every labelled candidate of other games whose home team differs; the
threshold keeps 97 % of the positives in out-of-fold scores of the training games (5 folds grouped
by game). Truth for the scores: the dev LLM release marks.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

STEP_MS, BEFORE_MS = 250, 6000
CLIP = (-4000, 2000)  # the clip of the rule: estimated release -4 s to +2 s
KEEP = 0.97
TOL_S = 2.0
WINDOW_S = (3.0, 8.0)
BOOT = 2000
C = 0.05


def match(
    marks: list[float], cands: list[float], tol: float | tuple[float, float]
) -> tuple[list[bool], int]:
    """As shot_segments_eval._match: per mark hit, number of candidates used (nearest first)."""
    before, after = (tol, tol) if isinstance(tol, float) else tol
    pairs = sorted(
        (abs(c - m), i, j)
        for i, m in enumerate(marks)
        for j, c in enumerate(cands)
        if -before <= c - m <= after
    )
    hit, used = [False] * len(marks), set()
    for _, i, j in pairs:
        if not hit[i] and j not in used:
            hit[i] = True
            used.add(j)
    return hit, len(used)


def pool(f: np.ndarray) -> np.ndarray:
    """(n, frames, d) -> mean, max and five chunk means over the clip frames."""
    a, b = (CLIP[0] + BEFORE_MS) // STEP_MS, (CLIP[1] + BEFORE_MS) // STEP_MS + 1
    x = f[:, a:b].astype(np.float32)
    parts = [x.mean(1), x.max(1)] + [c.mean(1) for c in np.array_split(x, 5, axis=1)]
    return np.concatenate(parts, 1)


def head() -> object:
    return make_pipeline(StandardScaler(), LogisticRegression(C=C, max_iter=2000))


def threshold(xs: np.ndarray, y: np.ndarray, groups: np.ndarray) -> float:
    ug = np.unique(groups)
    rng = np.random.default_rng(0)
    folds = np.array_split(rng.permutation(ug), 5)
    oof = np.full(len(y), np.nan)
    for fg in folds:
        te = np.isin(groups, fg)
        if len(np.unique(y[~te])) < 2:
            continue
        oof[te] = head().fit(xs[~te], y[~te]).predict_proba(xs[te])[:, 1]
    pos = oof[(y == 1) & ~np.isnan(oof)]
    return float(np.quantile(pos, 1 - KEEP))


def seg_metrics(rec: dict, keep: list[bool]) -> dict:
    marks = [m for m in rec["marks"] if m["t_s"] is not None]
    sure = [m["t_s"] for m in marks if m["status"] == "ok"]
    allm = [m["t_s"] for m in marks]
    est = [c["goal_ms"] / 1000 for c, k in zip(rec["candidates"], keep, strict=True) if k]
    peak = [c["t_ms"] / 1000 for c, k in zip(rec["candidates"], keep, strict=True) if k]
    # the window is about the peak (t_ms) relative to the release, as in shot_segments_eval
    h2, _ = match(sure, est, TOL_S)
    hw, _ = match(sure, peak, WINDOW_S)
    _, u2 = match(allm, est, TOL_S)
    _, uw = match(allm, peak, WINDOW_S)
    return {
        "sure": len(sure),
        "hit2": sum(h2),
        "hitw": sum(hw),
        "n": len(est),
        "used2": u2,
        "usedw": uw,
        "min": (rec["duration_s"] or 0) / 60,
    }


def summary(per: dict[str, list[dict]]) -> dict:
    s = {
        k: sum(m[k] for ms in per.values() for m in ms)
        for k in ("sure", "hit2", "hitw", "n", "used2", "usedw", "min")
    }
    nan = float("nan")
    return {
        "recall_2s": s["hit2"] / s["sure"] if s["sure"] else nan,
        "recall_window": s["hitw"] / s["sure"] if s["sure"] else nan,
        "precision_2s": s["used2"] / s["n"] if s["n"] else nan,
        "precision_window": s["usedw"] / s["n"] if s["n"] else nan,
        "cand_per_min": s["n"] / s["min"] if s["min"] else nan,
        **s,
    }


def boot(base: dict, new: dict) -> dict:
    games = sorted(base)
    rng = np.random.default_rng(1)
    keys = ("recall_2s", "recall_window", "precision_2s", "precision_window")
    draws = {k: [] for k in keys}
    gain = []
    for _ in range(BOOT):
        pick = rng.choice(games, len(games))
        b = summary({i: base[g] for i, g in enumerate(pick)})
        n = summary({i: new[g] for i, g in enumerate(pick)})
        for k in keys:
            draws[k].append(n[k])
        gain.append(n["precision_2s"] - b["precision_2s"])
    ci = {
        k: [float(np.nanpercentile(v, 2.5)), float(np.nanpercentile(v, 97.5))]
        for k, v in draws.items()
    }
    ci["precision_2s_gain"] = [
        float(np.nanpercentile(gain, 2.5)),
        float(np.nanpercentile(gain, 97.5)),
    ]
    return ci


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cands", type=Path)
    ap.add_argument("kout", type=Path)
    ap.add_argument("--feats", default="mnv3")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--preds", type=Path, help="preds.json of x3d_push.py instead of a head here")
    a = ap.parse_args()
    recs = json.loads(a.cands.read_text())
    if a.preds:
        from_preds(recs, json.loads(a.preds.read_text()), a.out)
        return
    order = json.loads((a.kout / "index.json").read_text())
    feats = np.load(a.kout / f"feats_{a.feats}.npy")
    if feats.ndim == 5:  # grid features: flatten the grid into the channels
        feats = feats.reshape(feats.shape[0], feats.shape[1], -1)
    pos = {tuple(o): i for i, o in enumerate(order)}
    rows = [(r, ci, c) for r in recs for ci, c in enumerate(r["candidates"])]
    xs = pool(np.stack([feats[pos[(r["seg"], ci)]] for r, ci, _ in rows]))
    y = np.array([-1 if c["label"] is None else c["label"] for _, _, c in rows])
    game = np.array([r["game"] for r, _, _ in rows])
    home = np.array([r["home"] for r, _, _ in rows])
    dev_games = sorted({r["game"] for r in recs if r["dev"] and r["marks"]})
    base: dict[str, list] = {}
    new: dict[str, list] = {}
    folds = {}
    for g in dev_games:
        h = home[game == g][0]
        tr = (game != g) & (home != h) & (y >= 0)
        model = head().fit(xs[tr], y[tr])
        thr = threshold(xs[tr], y[tr], game[tr])
        base[g], new[g] = [], []
        for r in recs:
            if r["game"] != g:
                continue
            idx = [k for k, (rr, _, _) in enumerate(rows) if rr is r]
            p = model.predict_proba(xs[idx])[:, 1] if idx else np.array([])
            base[g].append(seg_metrics(r, [True] * len(idx)))
            new[g].append(seg_metrics(r, list(p >= thr)))
        folds[g] = {
            "train": int(tr.sum()),
            "train_pos": int((y[tr] == 1).sum()),
            "thr": thr,
            "base": summary({g: base[g]}),
            "new": summary({g: new[g]}),
        }
        print(
            g,
            folds[g]["train"],
            round(thr, 3),
            {
                k: round(v, 3)
                for k, v in folds[g]["new"].items()
                if k.startswith(("recall", "precision"))
            },
            flush=True,
        )
    report(base, new, folds, a.feats, a.out)


def from_preds(recs: list[dict], preds: dict, out: Path | None) -> None:
    """Metrics from per-game thresholds and probabilities computed elsewhere (x3d_push.py)."""
    base: dict[str, list] = {}
    new: dict[str, list] = {}
    folds = {}
    for g, pg in sorted(preds.items()):
        base[g], new[g] = [], []
        for r in recs:
            if r["game"] != g:
                continue
            p = [pg["probs"][f"{r['seg']}|{ci}"] for ci in range(len(r["candidates"]))]
            base[g].append(seg_metrics(r, [True] * len(p)))
            new[g].append(seg_metrics(r, [q >= pg["thr"] for q in p]))
        folds[g] = {
            "train": pg["train"],
            "thr": pg["thr"],
            "kind": pg.get("kind"),
            "new": summary({g: new[g]}),
        }
    report(base, new, folds, "preds", out)


def report(base: dict, new: dict, folds: dict, feats: str, out: Path | None) -> None:
    res = {
        "feats": feats,
        "base": summary(base),
        "new": summary(new),
        "ci_base": boot(base, base),
        "ci_new": boot(base, new),
        "folds": folds,
    }
    b, n, ci = res["base"], res["new"], res["ci_new"]
    res["go"] = bool(
        n["recall_window"] >= 0.95
        and n["precision_2s"] >= 0.40
        and ci["precision_2s_gain"][0] > 0.10
    )
    for k in ("recall_2s", "recall_window", "precision_2s", "precision_window", "cand_per_min"):
        print(f"{k:18s} {b[k]:.3f} -> {n[k]:.3f}  {ci.get(k, '')}")
    print("gain precision_2s CI", ci["precision_2s_gain"], "GO" if res["go"] else "NO-GO")
    if out:
        out.write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
