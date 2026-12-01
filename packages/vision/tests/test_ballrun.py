from __future__ import annotations

import io
import shutil
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
import onnx
import pytest
from onnx import TensorProto, helper

from handball_vision import ballrun, observe
from handball_vision.ballnet import CANDS_FILE, BallNet, load_ball_cands
from handball_vision.synthetic import SyntheticConfig, SyntheticMatch

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


class _FakeNet:
    """Stands in for `ballnet.BallNet`: one candidate per triplet, from the centre frame's mean."""

    def run(self, triplets: list[list[np.ndarray]]) -> list[list[tuple[float, float, float]]]:
        return [[(round(float(t[1].mean()), 2), 10.0, 0.5)] for t in triplets]


class _Nobody:
    source = "model"
    model = "none"

    def detect(self, frames: list[Any]) -> list[list[Any]]:
        return [[] for _ in frames]


def _tiny_net(path: Path) -> Path:
    """Mean over the 9 channels / 255, 4 x 4 average pool (float input, as export_onnx.py)."""
    x = helper.make_tensor_value_info("frames", TensorProto.FLOAT, ["n", 9, "h", "w"])
    y = helper.make_tensor_value_info("heatmap", TensorProto.FLOAT, ["n", 1, "h4", "w4"])
    nodes = [
        helper.make_node("ReduceMean", ["frames"], ["m"], axes=[1], keepdims=1),
        helper.make_node("AveragePool", ["m"], ["p"], kernel_shape=[4, 4], strides=[4, 4]),
        helper.make_node("Mul", ["p", "s"], ["heatmap"]),
    ]
    scale = helper.make_tensor("s", TensorProto.FLOAT, [], [1 / 255])
    graph = helper.make_graph(nodes, "tiny", [x], [y], initializer=[scale])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 8
    onnx.save(model, str(path))
    return path


@pytest.fixture(scope="module")
def video(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("v") / "proxy.mp4"
    SyntheticMatch(SyntheticConfig(seconds=2, pan=1.0)).write(path)
    return path


def test_candidates_equal_the_observation_pass(video: Path) -> None:
    obs = observe.observe(video, _Nobody(), ball_net=_FakeNet(), ball_every=3, ball_batch=4)
    cands, frames, fps, _ = ballrun.candidates(video, _FakeNet(), every=3, batch=4)  # type: ignore[arg-type]
    assert cands == obs.ball_cands and cands
    assert (frames, fps) == (obs.total, obs.fps)
    assert all(f % 3 == 0 for f in cands)


def test_candidates_stop_at_the_deadline(video: Path) -> None:
    ticks = iter(range(0, 10_000, 100))
    with pytest.raises(TimeoutError):
        ballrun.candidates(video, _FakeNet(), every=3, deadline=-1.0, clock=lambda: next(ticks))  # type: ignore[arg-type]


class _Resp(io.BytesIO):
    status = 200

    def __enter__(self) -> _Resp:
        return self

    def __exit__(self, *a: object) -> None:
        self.close()


class _Opener:
    def __init__(self, video: Path) -> None:
        self.video = video
        self.put: dict[str, bytes] = {}

    def __call__(self, req: urllib.request.Request, timeout: float = 0) -> _Resp:
        if req.get_method() == "PUT":
            assert isinstance(req.data, bytes)
            self.put[req.full_url] = req.data
            return _Resp(b"")
        assert req.full_url == "https://s3.test/proxy.mp4?sig"
        return _Resp(self.video.read_bytes())


def test_job_fetches_runs_and_puts(video: Path, tmp_path: Path) -> None:
    net = _tiny_net(tmp_path / "ball_tiny-0123456789ab.onnx")
    opener = _Opener(video)
    info = ballrun.job(
        "https://s3.test/proxy.mp4?sig",
        "https://s3.test/ball_cands.npz?put",
        net,
        "ball_tiny-0123456789ab",
        every=3,
        width=640,
        timeout_s=600,
        opener=opener,
    )
    assert list(opener.put) == ["https://s3.test/ball_cands.npz?put"]
    out = tmp_path / CANDS_FILE
    out.write_bytes(opener.put["https://s3.test/ball_cands.npz?put"])
    got = load_ball_cands(
        out, model="ball_tiny-0123456789ab", every=3, width=640, frames=info["frames"]
    )
    # the same as the net run over the video here
    want, frames, _, _ = ballrun.candidates(video, BallNet([net], width=640), every=3)
    assert got == want and frames == info["frames"]
    assert info["centres"] == len(want) and info["providers"][-1] == "CPUExecutionProvider"


def test_job_refuses_another_net(video: Path, tmp_path: Path) -> None:
    net = _tiny_net(tmp_path / "ball_tiny-0123456789ab.onnx")
    opener = _Opener(video)
    with pytest.raises(ValueError, match="holds ball_tiny"):
        ballrun.job(
            "https://s3.test/proxy.mp4?sig",
            "https://x?put",
            net,
            "ball_hrp1",
            3,
            640,
            600,
            opener=opener,
        )
    assert opener.put == {}
