"""The ball net alone over a whole video: the job of the remote GPU in the hybrid way
(docs/plans/modal-gpu.md; the Modal function in `apps/ball-modal/app.py` calls `job`).

`candidates` feeds every decoded frame to `BallCandidates`, exactly as the observation pass does
(`observe.observe` with `ball_net`), so the result equals the candidates a GPU worker would
store. `job` fetches the proxy from a presigned GET URL, runs `candidates` and puts
`ball_cands.npz` (`ballnet.save_ball_cands`) to a presigned PUT URL. It holds no keys: the URLs
are all it gets. Stops with `TimeoutError` after `timeout_s`.
"""

from __future__ import annotations

import shutil
import tempfile
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from handball_vision.ballnet import CANDS_FILE, BallCandidates, BallNet, Peak, save_ball_cands
from handball_vision.video_io import _open, iter_frames

CHUNK = 1 << 20


def candidates(
    video: Path,
    net: BallNet,
    every: int,
    batch: int = 8,
    deadline: float | None = None,
    progress: Callable[[float], None] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[dict[int, list[Peak]], int, float, float]:
    """(candidates, frames read, fps, net seconds) of the whole video."""
    _, _, fps, total = _open(video)
    balls = BallCandidates(net, fps, every=every, batch=batch)
    count = 0
    try:
        for n, frame in enumerate(iter_frames(video)):
            balls.add(n, frame)
            count = n + 1
            if n % 500 == 0:
                if deadline is not None and clock() > deadline:
                    raise TimeoutError(f"ball net stopped at frame {n} of {total}: time is up")
                if progress and total:
                    progress(min(1.0, n / total))
    finally:
        balls.finish()
    return balls.result, count, fps, balls.busy_s


def _https(url: str) -> str:
    if not url.startswith("https://"):
        raise ValueError("presigned URLs must be https")
    return url


def _fetch(url: str, dst: Path, opener: Callable[..., Any]) -> int:
    req = urllib.request.Request(_https(url))  # noqa: S310 (https only)
    with opener(req, timeout=60) as resp, dst.open("wb") as out:
        shutil.copyfileobj(resp, out, CHUNK)
    return dst.stat().st_size


def _put(url: str, src: Path, opener: Callable[..., Any]) -> None:
    data = src.read_bytes()
    req = urllib.request.Request(  # noqa: S310 (https only)
        _https(url),
        data=data,
        method="PUT",
        headers={"Content-Type": "application/octet-stream", "Content-Length": str(len(data))},
    )
    with opener(req, timeout=120) as resp:
        if not 200 <= resp.status < 300:
            raise OSError(f"upload of {CANDS_FILE} answered {resp.status}")


def job(
    video_url: str,
    put_url: str,
    model_path: Path,
    model: str,
    every: int,
    width: int,
    timeout_s: float,
    *,
    batch: int = 8,
    opener: Callable[..., Any] = urllib.request.urlopen,
    clock: Callable[[], float] = time.monotonic,
    progress: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Fetch, run, put. `model` is the name the worker expects back (`HB_MODAL_BALL_MODEL`): it
    must be the stem of `model_path`, the net this image holds."""
    started = clock()
    if Path(model_path).stem != model:
        raise ValueError(f"asked for ball net {model}, this image holds {Path(model_path).stem}")
    work = Path(tempfile.mkdtemp(prefix="ballrun-"))
    try:
        video = work / "proxy.mp4"
        size = _fetch(video_url, video, opener)
        fetched = clock()
        net = BallNet([model_path], width=width)
        cands, frames, fps, busy = candidates(
            video,
            net,
            max(1, every),
            batch=batch,
            deadline=started + timeout_s,
            progress=progress,
            clock=clock,
        )
        out = work / CANDS_FILE
        save_ball_cands(
            out, cands, model=model, every=max(1, every), width=width, frames=frames, fps=fps
        )
        _put(put_url, out, opener)
        return {
            "model": model,
            "frames": frames,
            "centres": len(cands),
            "video_mb": round(size / 1e6, 1),
            "fetch_s": round(fetched - started, 1),
            "net_s": round(busy, 1),
            "wall_s": round(clock() - started, 1),
            "providers": net.sessions[0].get_providers(),
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)
