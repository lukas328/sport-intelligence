"""YOLOX input that follows the frame shape (detection.FIT_ASPECT)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from handball_vision import detection as det
from handball_vision.detection import YoloxDetector, _input_shape, _yolox_grid

MODELS = Path(__file__).resolve().parents[3] / "data" / "models"


def test_wide_frames_get_a_wide_input() -> None:
    assert _input_shape(720, 1280, 640) == (384, 640)  # 16:9: 360 rows, rounded up to 32
    assert _input_shape(1080, 1920, 640) == (384, 640)
    assert _input_shape(592, 1280, 640) == (320, 640)
    assert _input_shape(100, 1280, 640) == (64, 640)  # 50 rows, rounded up to 32
    assert _input_shape(1280, 720, 640) == (640, 640)  # portrait stays square
    assert _input_shape(640, 640, 640) == (640, 640)


def test_wide_grid_matches_the_head_layout() -> None:
    grid, stride = _yolox_grid(384, 640)
    assert len(grid) == len(stride) == 48 * 80 + 24 * 40 + 12 * 20 == 5040
    assert grid[:3].tolist() == [[0, 0], [1, 0], [2, 0]]  # columns run fastest
    assert grid[80].tolist() == [0, 1]
    sq_grid, sq_stride = _yolox_grid(640)
    assert len(sq_grid) == len(sq_stride) == 8400
    assert np.array_equal(sq_grid, _yolox_grid(640, 640)[0])


@pytest.mark.skipif(not (MODELS / "yolox_s.onnx").exists(), reason="YOLOX not downloaded")
def test_the_square_model_runs_on_a_wide_input() -> None:
    """The weights file declares 640 x 640; the redeclared session takes 384 x 640 and gives one
    row per anchor of the wide grid. Same boxes as the square input on real footage: plan
    «Laufzeit der Analyse auf der CPU» (3513 of 3535 people matched, median IoU 0.998)."""
    detector = YoloxDetector(MODELS / "yolox_s.onnx", threads=1)
    session, grid, _ = detector._for_shape(384, 640)
    assert session is not detector.session
    blob = np.full((1, 3, 384, 640), 114, np.float32)
    out = session.run(None, {session.get_inputs()[0].name: blob})[0]
    assert out.shape == (1, len(grid), 85) == (1, 5040, 85)
    assert detector._for_shape(384, 640)[0] is session  # built once
    frame = np.full((720, 1280, 3), 114, np.uint8)
    old = det.FIT_ASPECT
    try:
        det.FIT_ASPECT = True
        assert detector.detect([frame]) == [[]]
    finally:
        det.FIT_ASPECT = old


@pytest.mark.skipif(not (MODELS / "yolox_s.onnx").exists(), reason="YOLOX not downloaded")
def test_without_onnx_the_square_input_stays(monkeypatch: pytest.MonkeyPatch) -> None:
    """`onnx` redeclares the input; without it the detector keeps the square session and feeds
    it the square letterbox."""
    import builtins

    real_import = builtins.__import__

    def no_onnx(name: str, *args: object, **kwargs: object) -> object:
        if name == "onnx":
            raise ImportError(name)
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    detector = YoloxDetector(MODELS / "yolox_s.onnx", threads=1)
    monkeypatch.setattr(builtins, "__import__", no_onnx)
    monkeypatch.setattr(det, "FIT_ASPECT", True)
    assert detector._for_shape(384, 640)[0] is detector.session
    assert detector.detect([np.full((720, 1280, 3), 114, np.uint8)]) == [[]]
