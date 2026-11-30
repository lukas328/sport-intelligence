"""Shirt numbers around the shot candidates and the shooter of a candidate (handball_vision.shooter)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import av
import numpy as np
import pytest

from handball_vision import numbers as numbers_mod
from handball_vision import shooter
from handball_vision.detection import Detection

FPS = 25.0


@dataclass
class _Frame:
    index: int
    people: list[Detection]
    numbers: dict[int, tuple[int, float]] = field(default_factory=dict)


@dataclass
class _Obs:
    frames: list[_Frame]
    fps: float = FPS
    ball_cands: dict[int, list[tuple[float, float, float]]] = field(default_factory=dict)
    timings_s: dict[str, float] = field(default_factory=dict)


@dataclass
class _Point:
    track_id: int
    frame: int
    det_index: int | None


def _box(x: float, y: float, h: float = 120.0) -> Detection:
    return Detection(x - h / 4, y - h, x + h / 4, y, 0.9)


def test_window_frames_every_sixth_observed_frame() -> None:
    observed = range(0, 1000, 3)
    got = shooter.window_frames([10.0], FPS, observed)
    # -4 .. +1 s around 10 s: frames 150 .. 275, every 6th
    assert got == list(range(150, 276, 6))
    # overlapping windows are read once; frames not observed are left out
    both = shooter.window_frames([10.0, 11.0], FPS, observed)
    assert both == sorted(set(both)) and both[-1] == 300
    assert shooter.window_frames([10.0], FPS, range(0, 1000, 4)) == list(range(156, 276, 12))
    assert shooter.window_frames([1.0], FPS, observed)[0] == 0  # clipped at the start


def test_ball_near_takes_the_closest_frame_and_best_candidate() -> None:
    cands = {10: [(1.0, 1.0, 0.2), (5.0, 5.0, 0.9)], 13: [(9.0, 9.0, 1.0)]}
    assert shooter.ball_near(cands, 10, 3) == (5.0, 5.0)
    assert shooter.ball_near(cands, 12, 3) == (9.0, 9.0)
    assert shooter.ball_near(cands, 20, 3) is None
    assert shooter.ball_near({10: []}, 10, 3) is None


def test_chosen_people_near_the_ball_else_the_movers() -> None:
    still = [_box(100, 300), _box(400, 300), _box(700, 300), _box(1000, 300)]
    moved = [_box(100, 300), _box(400, 300), _box(760, 300), _box(1000, 340)]
    obs = _Obs([_Frame(0, still), _Frame(3, moved)], ball_cands={3: [(390.0, 250.0, 0.8)]})
    assert shooter.chosen_people(obs, 1, 3) == [1, 0]
    obs.ball_cands = {}
    assert shooter.chosen_people(obs, 1, 3) == [2, 3]
    assert shooter.chosen_people(obs, 0, 0) == []  # no ball, nothing before it


def _write_video(path: Path, n: int) -> None:
    """Frame k is a flat grey of brightness 2 k (frame identity survives the compression)."""
    container = av.open(str(path), "w")
    stream = container.add_stream("libx264", rate=int(FPS))
    stream.width, stream.height, stream.pix_fmt = 320, 240, "yuv420p"
    stream.options = {"g": "50", "crf": "10"}
    for k in range(n):
        img = np.full((240, 320, 3), 2 * k, np.uint8)
        for packet in stream.encode(av.VideoFrame.from_ndarray(img, format="bgr24")):
            container.mux(packet)
    for packet in stream.encode():
        container.mux(packet)
    container.close()


def test_decode_returns_only_the_wanted_frames(tmp_path: Path) -> None:
    video = tmp_path / "v.mp4"
    _write_video(video, 120)
    wanted = [3, 9, 15, 100, 106]  # two runs, a seek between them
    got = list(shooter._decode(video, wanted))
    assert [n for n, _ in got] == wanted
    for n, img in got:
        assert abs(float(img.mean()) - 2 * n) < 3
    assert list(shooter._decode(video, [])) == []


@dataclass
class _Reading:
    number: int
    confidence: float


class _Reader:
    """Reads the frame's brightness as the number of every box."""

    def __init__(self) -> None:
        self.calls = 0

    def read_player(self, frame: Any, box: tuple[float, ...]) -> _Reading:
        self.calls += 1
        return _Reading(round(float(frame.mean()) / 2), 0.9)


def test_read_windows_reads_the_two_nearest_in_the_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(numbers_mod, "sharp_enough", lambda frame, box: True)
    video = tmp_path / "v.mp4"
    _write_video(video, 120)
    people = [_box(40, 200, 100), _box(160, 200, 100), _box(280, 200, 100)]
    obs = _Obs([_Frame(k, list(people)) for k in range(0, 120, 3)])
    obs.ball_cands = {k: [(150.0, 150.0, 0.9)] for k in range(120)}
    reader = _Reader()
    got = shooter.read_windows(video, obs, [2.0], reader)
    read = {fo.index: fo.numbers for fo in obs.frames if fo.numbers}
    # 2 s - 4 s .. 2 s + 1 s: frames 0 .. 75, every 6th
    assert sorted(read) == list(range(0, 76, 6))
    for n, nums in read.items():
        assert sorted(nums) == [0, 1]  # the ball is over player 1, then player 0 is nearest
        assert all(abs(num - n) <= 2 for num, _ in nums.values())
    assert got["frames"] == 13 and got["crops"] == 26 == reader.calls
    assert obs.timings_s["shooter_numbers"] > 0


def test_shooter_is_the_track_nearest_the_ball_at_the_release() -> None:
    people = [_box(100, 300), _box(400, 300)]
    obs = _Obs([_Frame(k, list(people)) for k in range(0, 100, 3)])
    obs.ball_cands = {48: [(410.0, 230.0, 0.9)]}
    points = [_Point(7, k, 0) for k in range(0, 100, 3)] + [
        _Point(9, k, 1) for k in range(0, 100, 3)
    ]
    teams = {7: {"label": "home", "number": 4}, 9: {"label": "away", "number": None}}
    index = shooter.point_index(points)
    got = shooter.shooter_of(obs, index, teams, 2.0)
    assert got == {"track_id": 9, "team": "away", "number": None, "source": "ball"}
    teams[9]["number"] = 11
    assert shooter.shooter_of(obs, index, teams, 2.0)["number"] == 11  # type: ignore[index]
    # no ball near the release: the one who moved most
    obs.ball_cands = {}
    obs.frames[17].people = [_box(100, 300), _box(470, 300)]  # frame 51, nearest 2.0 s * 25 = 50
    got = shooter.shooter_of(obs, index, teams, 2.0)
    assert got is not None and got["track_id"] == 9 and got["source"] == "motion"
    # nothing observed near the release, or no track on the person
    assert shooter.shooter_of(obs, index, teams, 30.0) is None
    assert shooter.shooter_of(obs, {}, teams, 2.0) is None
