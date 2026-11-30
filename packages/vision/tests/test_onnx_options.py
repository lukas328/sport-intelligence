"""Every ONNX session of the analysis runs without spinning threads (onnx_options)."""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import onnxruntime as ort
import pytest

from handball_vision.onnx_options import NO_SPIN, session_options


def test_session_options_switch_spinning_off() -> None:
    opts = session_options()
    for key, value in NO_SPIN.items():
        assert opts.get_session_config_entry(key) == value
    assert opts.intra_op_num_threads == 0  # ORT's default
    assert session_options(2).intra_op_num_threads == 2


def _models() -> list[tuple[str, Any]]:
    from handball_vision.ballnet import BallNet
    from handball_vision.detection import OnnxDetector, YoloxDetector
    from handball_vision.identity import OnnxJerseyReader
    from handball_vision.numbers import NumberReader
    from handball_vision.reid import Embedder
    from handball_vision.roles import RoleClassifier

    m = Path("model.onnx")
    return [
        ("ballnet", lambda: BallNet([m], threads=2)),
        ("onnx_detector", lambda: OnnxDetector(m)),
        ("yolox", lambda: YoloxDetector(m, threads=2)),
        ("jersey", lambda: OnnxJerseyReader(m)),
        ("numbers", lambda: NumberReader(m, m, threads=2)),
        ("reid", lambda: Embedder(m, threads=2)),
        ("roles", lambda: RoleClassifier(m, threads=2)),
    ]


@pytest.mark.parametrize("name,make", _models(), ids=[n for n, _ in _models()])
def test_every_model_session_runs_without_spinning(
    name: str, make: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    made: list[Any] = []

    def fake_session(path: Any, options: Any = None, providers: Any = None) -> Any:
        made.append(options)
        session = MagicMock()
        session.get_modelmeta.return_value.custom_metadata_map = {"character": "0123456789"}
        return session

    monkeypatch.setattr(ort, "InferenceSession", fake_session)
    # the fake session cannot answer every question about the model's shapes
    with contextlib.suppress(Exception):
        make()
    assert made, f"{name}: no session made"
    for options in made:
        assert options is not None, f"{name}: session without options"
        for key, value in NO_SPIN.items():
            assert options.get_session_config_entry(key) == value, name
