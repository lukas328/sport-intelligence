"""Possession «position» (today's product: events.detect phases) on the product tracking of stored
observations, scored against the frozen labels (labels/truth.json, Horgen H1/H2, 609 s each). For
levers that change the tracking or the team labels (docs/plans/reid-rollen-dev.md); dev only.

    python poss_track.py CLIP_H1 CLIP_H2 OBS_H1 OBS_H2 [--roles] [--no-numbers] [--no-reclaim]

CLIP_*: the 10-min clips (the camera motion is estimated again from them); OBS_*: folders with
observations.npz (and play.json). Prints correct, coverage and precision on the seconds with a team,
and the share of «none» seconds given a team, as poss_eval.py does for its «position» method.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "eval"))
from identity_dev import _motion  # noqa: E402

from handball_gpu_worker.analysis import play_intervals  # noqa: E402
from handball_vision import observe as learned  # noqa: E402
from handball_vision import roles as role_rules  # noqa: E402
from handball_vision.events import detect  # noqa: E402

N_S = 609


def main() -> None:
    ap = argparse.ArgumentParser()
    for k in ("clip_h1", "clip_h2", "obs_h1", "obs_h2"):
        ap.add_argument(k, type=Path)
    ap.add_argument("--roles", action="store_true")
    ap.add_argument("--no-numbers", action="store_true")
    ap.add_argument("--no-reclaim", action="store_true")
    a = ap.parse_args()
    role_rules.RECLAIM_COLOUR_REFEREES = not a.no_reclaim
    raw = (HERE / "labels" / "truth.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == (HERE / "labels/truth.sha256").read_text().split()[0]
    truth = json.loads(raw)
    rows = []
    for h in ("h1", "h2"):
        clip, od = getattr(a, f"clip_{h}"), getattr(a, f"obs_{h}")
        mot = _motion(clip)
        obs = learned.load_observations(od / "observations.npz", mot)
        for fo in obs.frames:
            fo.embeds = {}
            if not a.roles:
                fo.roles = {}
            if a.no_numbers:
                fo.numbers = {}
        hall = mot.background()
        calib, _ = learned.auto_calibrate(obs, hall)
        play_file = od / "play.json"
        play = json.loads(play_file.read_text()) if play_file.exists() else None
        res = learned.track(obs, calib, {}, hall, play=play_intervals(play))
        fps = obs.fps
        labels = {t: str(v.get("label")) for t, v in res.teams.items()}
        pts = [(round(p.frame * 1000 / fps), p.track_id, p.x, p.y) for p in res.points]
        phases = detect(pts, labels).possessions
        for t in range(N_S):
            if truth[h][t] is None:
                continue
            ms = (t + 0.5) * 1000
            c = [p.team for p in phases if p.start_ms <= ms <= p.end_ms]
            rows.append((truth[h][t], c[-1] if c else None))
    team = [r for r in rows if r[0] != "none"]
    none = [r for r in rows if r[0] == "none"]
    prec = [p == t for t, p in team if p is not None]
    print(
        json.dumps(
            {
                "args": {"roles": a.roles, "no_numbers": a.no_numbers, "no_reclaim": a.no_reclaim},
                "seconds": len(rows),
                "correct": round(float(np.mean([p == t for t, p in team])), 4),
                "coverage": round(float(np.mean([p is not None for _, p in team])), 4),
                "precision": round(float(np.mean(prec)), 4) if prec else None,
                "team_on_none": round(float(np.mean([p is not None for _, p in none])), 4)
                if none
                else None,
            }
        )
    )


if __name__ == "__main__":
    main()
