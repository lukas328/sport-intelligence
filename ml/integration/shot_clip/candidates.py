"""Wurf-Clip-Klassifikator, Schritt 1: shot candidates with weak labels (docs/plans/wurf-clip-klassifikator.md).

Candidates: `goalcandidates.from_observations` on saved observations (rate <= 4, no clock), the
estimated release `goal_ms` as the clip centre. Labels per candidate:
  1    a shot (official log entry of a shot kind, release = log time - LOG_LAG_S; on dev segments
       the LLM release marks) within +-POS_S of goal_ms
  0    farther than NEG_S from every log entry (any kind) and every mark
  None in between (not used for training)

Games of the end test and of ball test set 2, and every game of their home teams, are left out
(Hallenregel, variant B). The end-test marks are never read.

    uv run --project packages/vision python ml/integration/shot_clip/candidates.py \
        LIBRARY_DIR OUT.json OBS_DIR [OBS_DIR ...]

OBS_DIR: downloaded observe outputs (any depth, one folder per segment with motion.npz and
observations.npz). LIBRARY_DIR: library/ of the Kaggle dataset handball-library-state.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "ml/data"))
sys.path.insert(0, str(ROOT / "ml/ball"))

import segment_clock as sc  # noqa: E402
from testset_pick import home_team  # noqa: E402

from handball_vision import goalcandidates as gc  # noqa: E402
from handball_vision import observe as ob  # noqa: E402
from handball_vision.motion import CameraMotion  # noqa: E402

ENDTEST = ROOT / "ml/gold/shot_endtest_segments.json"
BALL_TEST2 = ROOT / "ml/ball/test_games.json"
DEV_LABELS = ROOT / "ml/data/segment_labels"
DEV_MARKS = ROOT / "ml/gold/data/shot_release_dev_llm.json"
OFFICIAL = ROOT / "ml/data/official"
SHOT_KINDS = {
    "goal",
    "penalty_goal",
    "shot_saved",
    "shot_missed",
    "penalty_saved",
    "penalty_missed",
    "empty_goal",
}
LOG_LAG_S = 3.9  # log time - release, median of the 94 sure dev marks
POS_S = 2.0
NEG_S = 6.0
MAX_RATE = 4


def banned_homes() -> tuple[set[str], set[str]]:
    et = {s["game"] for s in json.loads(ENDTEST.read_text())}
    bt2 = set(json.loads(BALL_TEST2.read_text()))
    return et | bt2, {home_team(g) for g in et | bt2}


def allowed(game: str) -> bool:
    games, homes = banned_homes()
    return game not in games and home_team(game) not in homes


def seg_events(library: Path) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """segment stem -> {"game", "shots": [release s], "events": [s], "dev": bool}; and
    game -> kaggle dataset."""
    games = json.loads((library / "library.json").read_text())["games"]
    dataset = {g: v.get("kaggle_dataset", "") for g, v in games.items()}
    rows: dict[str, list[dict[str, Any]]] = {}
    dev_games = set()
    for f in sorted(DEV_LABELS.glob("*.json")):
        d = json.loads(f.read_text())
        dev_games.add(d["name"])
        rows[d["name"]] = d["entries"]
    for g, v in games.items():
        if g in rows or not allowed(g):
            continue
        off = sc.load_json(OFFICIAL / f"{re.sub(r'[.]f[0-9]+$', '', g)}.json", {})
        if not off.get("log") or not any(
            (s.get("clock") or {}).get("source") for s in v["segments"]
        ):
            continue
        rows[g] = sc.game_labels(g, v, off)["entries"]
    out: dict[str, dict[str, Any]] = {}
    for g, entries in rows.items():
        if not allowed(g):
            continue
        for e in entries:
            stem = e["segment"].removesuffix(".mp4")
            o = out.setdefault(stem, {"game": g, "shots": [], "events": [], "dev": g in dev_games})
            t = e["segment_ms"] / 1000 - LOG_LAG_S
            o["events"].append(t)
            if e["kind"] in SHOT_KINDS:
                o["shots"].append(t)
    marks = json.loads(DEV_MARKS.read_text())["shots"]
    by_seg: dict[str, list[dict[str, Any]]] = {}
    for m in marks:
        by_seg.setdefault(m["seg"], []).append(m)
    for stem, ms in by_seg.items():
        if stem not in out:
            continue  # banned game
        ms = [m for m in ms if m.get("t_s") is not None]
        out[stem]["shots"] = [m["t_s"] for m in ms if m["status"] != "not_visible"]
        out[stem]["events"] += [m["t_s"] for m in ms]
        out[stem]["marks"] = [
            {"t_s": m["t_s"], "kind": m["kind"], "status": m["status"]} for m in ms
        ]
    return out, dataset


def label(t: float, shots: list[float], events: list[float]) -> int | None:
    if any(abs(t - s) <= POS_S for s in shots):
        return 1
    if all(abs(t - s) > NEG_S for s in [*shots, *events]):
        return 0
    return None


def main() -> None:
    library, dst, *obs_dirs = (Path(a) for a in sys.argv[1:])
    segs, dataset = seg_events(library)
    found = {p.parent.name: p.parent for d in obs_dirs for p in d.rglob("observations.npz")}
    tmpl, shots_model = gc.load_template(), gc.load_shot_model()
    out = []
    for stem in sorted(segs):
        info = segs[stem]
        d = found.get(stem)
        if d is None:
            continue
        obs = ob.load_observations(d / "observations.npz", CameraMotion.load(d / "motion.npz"))
        res = gc.from_observations(obs, tmpl, shots_model, play=None)
        cands = [
            c for c in (res or {}).get("shots", {}).get("candidates", []) if c["rate"] <= MAX_RATE
        ]
        rec = {
            "seg": stem,
            "game": info["game"],
            "home": home_team(info["game"]),
            "dataset": dataset.get(info["game"]) or dataset.get(info["game"].split(".f")[0], ""),
            "dev": info["dev"],
            "duration_s": (res or {}).get("duration_s"),
            "marks": info.get("marks"),
            "log_shots": info["shots"] if not info.get("marks") else None,
            "candidates": [],
        }
        for c in cands:
            t = c["goal_ms"] / 1000
            rec["candidates"].append({**c, "label": label(t, info["shots"], info["events"])})
        out.append(rec)
        print(stem, len(cands), sum(c["label"] == 1 for c in rec["candidates"]), flush=True)
    Path(dst).write_text(json.dumps(out, indent=0))
    n = [c["label"] for r in out for c in r["candidates"]]
    print(len(out), "segments,", len(n), "candidates,", n.count(1), "pos,", n.count(0), "neg")


if __name__ == "__main__":
    main()
