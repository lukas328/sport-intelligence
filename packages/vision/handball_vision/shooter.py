"""Shirt numbers only around the shot candidates, and the shooter of each candidate (plan
`docs/plans/produkt-analyse-integration.md`, «Schützen-Nummer um die Wurf-Kandidaten»).

Reading every player costs about 1.4 x the video's length on the CPU. Here a second decode reads
only short windows around the estimated release of each shot candidate, every `EVERY`-th frame,
and only the players nearest the ball (the ball net's candidates); without a ball nearby the
players who moved most. The readings go into the observations (`FrameObservation.numbers`)
before tracking, so the number vote works as with the full reading. After tracking, the shooter
of a candidate is the track nearest the ball at the estimated release."""

from __future__ import annotations

import math
import time
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from handball_vision.detection import Detection
from handball_vision.video_io import _open

WINDOW_S = (-4.0, 1.0)  # around the estimated release (shot candidate peak minus its offset)
EVERY = 6  # every 6th video frame inside a window
NEAREST = 2  # players read per frame
BALL_GAP_S = 0.4  # a ball candidate this close in time counts for the frame
SEEK_GAP_S = 2.0  # a gap longer than this between two wanted frames is skipped by seeking


def window_frames(
    release_s: Iterable[float],
    fps: float,
    observed: Iterable[int],
    window: tuple[float, float] = WINDOW_S,
    every: int = EVERY,
) -> list[int]:
    """The observed frames (people detected) every `every`-th video frame inside the windows."""
    seen = set(observed)
    out: set[int] = set()
    for t in release_s:
        a = max(0, math.ceil((t + window[0]) * fps))
        b = math.floor((t + window[1]) * fps)
        out.update(n for n in range(a - a % every, b + 1, every) if n >= a and n in seen)
    return sorted(out)


def ball_near(
    ball_cands: dict[int, list[tuple[float, float, float]]], n: int, gap: int
) -> tuple[float, float] | None:
    """The ball net's best candidate in the frame nearest `n` (at most `gap` frames away)."""
    for d in range(gap + 1):
        for m in (n - d, n + d) if d else (n,):
            row = ball_cands.get(m)
            if row:
                x, y, _ = max(row, key=lambda c: c[2])
                return float(x), float(y)
    return None


def box_distance(d: Detection, xy: tuple[float, float]) -> float:
    """Pixels from the point to the box (0 inside)."""
    x, y = xy
    dx = max(d.x1 - x, 0.0, x - d.x2)
    dy = max(d.y1 - y, 0.0, y - d.y2)
    return math.hypot(dx, dy)


def nearest_people(people: Sequence[Detection], xy: tuple[float, float], k: int) -> list[int]:
    return sorted(range(len(people)), key=lambda i: box_distance(people[i], xy))[:k]


def moving_people(people: Sequence[Detection], before: Sequence[Detection], k: int) -> list[int]:
    """The `k` people who moved most since the previous observed frame (box centres, matched to
    the nearest box there, in box heights)."""
    if not before:
        return []
    prev = np.array([((d.x1 + d.x2) / 2, (d.y1 + d.y2) / 2) for d in before])
    moved = []
    for i, d in enumerate(people):
        c = np.array(((d.x1 + d.x2) / 2, (d.y1 + d.y2) / 2))
        step = float(np.min(np.hypot(*(prev - c).T)))
        moved.append((step / max(1.0, d.y2 - d.y1), i))
    return [i for _, i in sorted(moved, reverse=True)[:k]]


def chosen_people(obs: Any, k: int, n_frame: int, nearest: int = NEAREST) -> list[int]:
    """Who to read on observation `k` (frame `n_frame`): near the ball, else the movers."""
    fo = obs.frames[k]
    gap = max(1, round(BALL_GAP_S * (obs.fps or 25.0)))
    ball = ball_near(obs.ball_cands, n_frame, gap)
    if ball is not None:
        return nearest_people(fo.people, ball, nearest)
    before = obs.frames[k - 1].people if k > 0 else []
    return moving_people(fo.people, before, nearest)


def _decode(path: Path, wanted: list[int]) -> Iterable[tuple[int, Any]]:
    """(frame index, BGR image) of the wanted frames: decodes runs of close frames, seeks over
    the gaps between them. Frame indices count from the first frame, as `observe` does."""
    if not wanted:
        return
    container, stream, fps, _ = _open(path)
    tb = float(stream.time_base or 0)
    start = float(stream.start_time or 0) * tb
    runs: list[list[int]] = [[wanted[0]]]
    for n in wanted[1:]:
        if (n - runs[-1][-1]) / fps > SEEK_GAP_S:
            runs.append([n])
        else:
            runs[-1].append(n)
    try:
        for run in runs:
            todo = set(run)
            target = start + run[0] / fps
            container.seek(
                int(max(0.0, target - 0.1) / tb), stream=stream, any_frame=False, backward=True
            )
            for frame in container.decode(stream):
                if frame.time is None:
                    continue
                n = round((frame.time - start) * fps)
                if n in todo:
                    todo.discard(n)
                    yield n, frame.to_ndarray(format="bgr24")
                if n >= run[-1] or not todo:
                    break
    finally:
        container.close()


def read_windows(
    path: Path,
    obs: Any,
    release_s: Sequence[float],
    reader: Any,  # handball_vision.numbers.NumberReader
    window: tuple[float, float] = WINDOW_S,
    every: int = EVERY,
    nearest: int = NEAREST,
) -> dict[str, float]:
    """Reads shirt numbers in the windows around `release_s` into `obs.frames[*].numbers` (the
    people the full reading would read too: large, sharp, fully inside the frame). Returns the
    cost counters."""
    from handball_vision.observe import read_numbers

    t0 = time.perf_counter()
    by_index = {fo.index: k for k, fo in enumerate(obs.frames)}
    wanted = window_frames(release_s, obs.fps or 25.0, by_index, window, every)
    calls0 = getattr(reader, "calls", 0)
    read_s = 0.0
    frames = 0
    for n, image in _decode(path, wanted):
        k = by_index[n]
        fo = obs.frames[k]
        pick = chosen_people(obs, k, n, nearest)
        if not pick:
            continue
        t1 = time.perf_counter()
        got = read_numbers(reader, image, [fo.people[i] for i in pick])
        read_s += time.perf_counter() - t1
        frames += 1
        fo.numbers = {**fo.numbers, **{pick[j]: v for j, v in got.items()}}
    total = time.perf_counter() - t0
    obs.timings_s["shooter_numbers"] = obs.timings_s.get("shooter_numbers", 0.0) + total
    return {
        "windows": len(release_s),
        "frames": frames,
        "crops": getattr(reader, "calls", 0) - calls0,
        "read_s": round(read_s, 2),
        "total_s": round(total, 2),
    }


def point_index(points: Iterable[Any]) -> dict[tuple[int, int], int]:
    """(frame, person index in the frame) -> track id, from the tracking result's points."""
    return {(p.frame, p.det_index): p.track_id for p in points if p.det_index is not None}


def shooter_of(
    obs: Any,
    index: dict[tuple[int, int], int],  # point_index(result.points)
    teams: dict[int, dict[str, Any]],
    release_s: float,
    search_s: float = 0.5,
) -> dict[str, Any] | None:
    """The track nearest the ball at the estimated release (the observed frame closest to it
    within `search_s` that has a ball; else the person who moved most there), with its team and
    voted number; None when no track is found."""
    fps = obs.fps or 25.0
    n0 = release_s * fps
    near = sorted(
        (k for k, fo in enumerate(obs.frames) if abs(fo.index - n0) <= search_s * fps),
        key=lambda k: abs(obs.frames[k].index - n0),
    )
    if not near:
        return None
    gap = max(1, round(BALL_GAP_S * fps))
    pick: tuple[int, int] | None = None
    source = "ball"
    for k in near:
        fo = obs.frames[k]
        ball = ball_near(obs.ball_cands, fo.index, gap)
        if ball is not None and fo.people:
            pick = (fo.index, nearest_people(fo.people, ball, 1)[0])
            break
    if pick is None:
        source = "motion"
        k = near[0]
        moved = moving_people(obs.frames[k].people, obs.frames[k - 1].people if k else [], 1)
        if not moved:
            return None
        pick = (obs.frames[k].index, moved[0])
    tid = index.get(pick)
    if tid is None or tid not in teams:
        return None
    team = teams[tid]
    number = team.get("number")
    return {
        "track_id": int(tid),
        "team": team.get("label"),
        "number": int(number) if number is not None else None,
        "source": source,
    }
