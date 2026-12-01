"""Modal app «handball-ball»: the ball net alone on a T4 for the hybrid way
(docs/plans/modal-gpu.md). The CPU worker spawns `ball_cands` (handball_gpu_worker.ballremote)
with presigned URLs; the work itself is `handball_vision.ballrun.job`.

Deploy (the deploy workflow does it, only while no analysis runs; needs MODAL_TOKEN_ID and
MODAL_TOKEN_SECRET):

    HB_MODAL_MODEL_FILE=/tmp/ball_hrp1_fp16_u8-8efd55d05333.onnx \
        uv run modal deploy apps/ball-modal/app.py --env staging

HB_MODAL_MODEL_FILE: the exported net, fetched from the artifacts bucket and checked against its
SHA-256 before the deploy. Its file stem is the net's name the worker asks for
(HB_MODAL_BALL_MODEL); the function refuses any other name.

Region: containers in the EEA (region "eu"), inputs routed through Dublin. No secrets, no volume:
the URLs are all the function gets, the proxy lives in /tmp only while it runs.

LICENCE NOTE (test phase only): hrp1 was trained with DeepSport data (non-commercial,
ml/ball/LINEAGE.md); it must be replaced before a real go-live.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import modal

REPO = Path(__file__).resolve().parents[2]
MODEL = Path(os.environ.get("HB_MODAL_MODEL_FILE", "/models/ball.onnx"))
TIMEOUT_S = 4 * 3600  # Modal's own limit; the worker passes the run's limit (video + 30 min)

image = (
    # CUDA 12.6 and cuDNN 9 as system libraries, as Dockerfile.cuda (onnxruntime-gpu below 1.24)
    modal.Image.from_registry("nvidia/cuda:12.6.3-cudnn-runtime-ubuntu24.04", add_python="3.12")
    .pip_install(
        "onnxruntime-gpu==1.22.0",
        "numpy>=2.1,<3",
        "opencv-python-headless>=4.10,<5",
        "av>=14,<17",
    )
    .env({"PYTHONPATH": "/src"})
    .add_local_dir(
        str(REPO / "packages/vision/handball_vision"),
        "/src/handball_vision",
        ignore=["**/__pycache__"],
    )
)
if MODEL.is_file():  # at deploy time; inside the container the file is already in the image
    image = image.add_local_file(str(MODEL), f"/models/{MODEL.name}")

app = modal.App("handball-ball", image=image)


@app.function(
    gpu="T4",
    cpu=2.0,
    memory=8192,
    region="eu",
    routing_region="eu-west",
    timeout=TIMEOUT_S,
    retries=0,  # a preempted run fails: the worker keeps the YOLOX ball (budget stays exact)
    max_containers=2,
    scaledown_window=60,
)
def ball_cands(
    video_url: str, put_url: str, model: str, every: int, width: int, timeout_s: float
) -> dict[str, Any]:
    from handball_vision import ballrun

    nets = sorted(Path("/models").glob("*.onnx"))
    if len(nets) != 1:
        raise RuntimeError(f"expected one ball net in the image, found {[p.name for p in nets]}")
    return ballrun.job(
        video_url, put_url, nets[0], model, every, width, min(float(timeout_s), TIMEOUT_S - 120)
    )
