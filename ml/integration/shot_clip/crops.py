"""Wurf-Clip-Klassifikator, Versuch 2: crop position per candidate (docs/plans/wurf-clip-klassifikator.md).

The crop follows the players: the median x of the person boxes (frame px of the observe pass,
observe.json "width") from release - 1.5 s to release + 0.5 s, as a fraction of the frame width.
In an attack the players bunch around the goal area, so the crop holds shooter and goal. Without
people in that window: the frame centre.

    uv run --project packages/vision python ml/integration/shot_clip/crops.py CANDS.json OUT.json OBS_DIR...
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from handball_vision import observe as ob
from handball_vision.motion import CameraMotion

BEFORE_S, AFTER_S = 1.5, 0.5


def main() -> None:
    src, dst, *obs_dirs = (Path(a) for a in sys.argv[1:])
    recs = json.loads(src.read_text())
    found = {p.parent.name: p.parent for d in obs_dirs for p in d.rglob("observations.npz")}
    for r in recs:
        d = found[r["seg"]]
        width = float(json.loads((d / "observe.json").read_text()).get("width") or 960)
        obs = ob.load_observations(d / "observations.npz", CameraMotion.load(d / "motion.npz"))
        fps = float(obs.fps) or 25.0
        t = np.array([fo.index / fps for fo in obs.frames])
        for c in r["candidates"]:
            g = c["goal_ms"] / 1000
            xs = [
                (p.x1 + p.x2) / 2
                for k in np.flatnonzero((t >= g - BEFORE_S) & (t <= g + AFTER_S))
                for p in obs.frames[k].people
            ]
            c["crop_x"] = round(float(np.median(xs)) / width, 3) if xs else 0.5
        print(r["seg"], [c["crop_x"] for c in r["candidates"]], flush=True)
    dst.write_text(json.dumps(recs, indent=0))


if __name__ == "__main__":
    main()
