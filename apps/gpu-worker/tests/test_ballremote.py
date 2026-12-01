from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import fakeredis
import pytest
from structlog.testing import capture_logs

from handball_gpu_worker import ballremote
from handball_jobkit import JobSettings
from handball_vision.ballnet import CANDS_FILE, save_ball_cands

KEY = "o/m/a/analysis/" + CANDS_FILE


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


class FakeS3:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.signed: list[tuple[str, str, int]] = []

    def generate_presigned_url(self, op: str, Params: dict[str, str], ExpiresIn: int) -> str:  # noqa: N803
        self.signed.append((op, Params["Key"], ExpiresIn))
        return f"https://s3.test/{Params['Bucket']}/{Params['Key']}?{op}"

    def download_file(self, bucket: str, key: str, filename: str, Config: Any = None) -> None:  # noqa: N803
        shutil.copy(self.root / bucket / key, filename)


class FakeCall:
    def __init__(self, result: Any = None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.cancelled = False
        self.timeouts: list[float | None] = []

    def get(self, timeout: float | None = None) -> Any:
        self.timeouts.append(timeout)
        if self.error is not None:
            raise self.error
        return self.result

    def cancel(self) -> None:
        self.cancelled = True


class FakeFunction:
    def __init__(self, call: FakeCall | None = None, error: Exception | None = None) -> None:
        self.call = call or FakeCall({"centres": 3})
        self.error = error
        self.kwargs: dict[str, Any] = {}

    def __call__(self, settings: JobSettings) -> FakeFunction:
        if self.error is not None:
            raise self.error
        return self

    def spawn(self, **kwargs: Any) -> FakeCall:
        self.kwargs = kwargs
        return self.call


class ModalTimeoutError(Exception):
    """Named like Modal's own timeout."""


def settings(**over: Any) -> JobSettings:
    args: dict[str, Any] = {
        "ball_backend": "modal",
        "modal_ball_model": "hrp1",
        "modal_budget_usd": 20.0,
        "modal_usd_per_hour": 1.31,
        "s3_bucket_artifacts": "artifacts",
    }
    return JobSettings(**(args | over))


def put_cands(root: Path, frames: int = 300, model: str = "hrp1") -> None:
    path = root / "artifacts" / KEY
    path.parent.mkdir(parents=True, exist_ok=True)
    cands = {f: [(1.0 * f, 2.0, 0.5)] for f in range(0, frames, 3)}
    save_ball_cands(path, cands, model=model, every=3, width=1280, frames=frames, fps=25.0)


def run_start(
    s: JobSettings,
    s3: FakeS3,
    redis: Any,
    fn: Any,
    video_s: float | None = 5940.0,
    clock: Clock | None = None,
    job: str = "j1",
) -> tuple[ballremote.RemoteBall | None, str]:
    return ballremote.start(
        s,
        s3,
        "videos",
        "o/m/a/proxy.mp4",
        KEY,
        job,
        video_s,
        redis=redis,
        function=fn,
        clock=clock or Clock(),
    )


def booked(redis: Any) -> dict[str, float]:
    return {k.decode(): float(v) for k, v in redis.hgetall(ballremote.BUDGET_KEY).items()}


def test_off_by_default(tmp_path: Path) -> None:
    redis = fakeredis.FakeRedis()
    fn = FakeFunction()
    remote, why = ballremote.start(
        JobSettings(),
        FakeS3(tmp_path),
        "videos",
        "p.mp4",
        KEY,
        "j1",
        600.0,
        redis=redis,
        function=fn,
    )
    assert (remote, why) == (None, "off")
    assert fn.kwargs == {} and booked(redis) == {}


def test_run_reserves_signs_spawns_and_books(tmp_path: Path) -> None:
    redis, s3, fn, clock = fakeredis.FakeRedis(), FakeS3(tmp_path), FakeFunction(), Clock()
    remote, why = run_start(settings(), s3, redis, fn, clock=clock)
    assert why == "modal" and remote is not None
    timeout = 5940.0 + ballremote.TIMEOUT_EXTRA_S
    # worst case reserved: the timeout plus the start at 1.31 USD/h
    assert booked(redis)["j1"] == pytest.approx(
        (timeout + ballremote.BILLED_EXTRA_S) / 3600 * 1.31, abs=1e-3
    )
    assert [(op, key) for op, key, _ in s3.signed] == [
        ("get_object", "o/m/a/proxy.mp4"),
        ("put_object", KEY),
    ]
    assert all(exp >= timeout for _, _, exp in s3.signed)
    assert fn.kwargs["video_url"].endswith("proxy.mp4?get_object")
    assert fn.kwargs["put_url"].endswith(CANDS_FILE + "?put_object")
    assert (fn.kwargs["model"], fn.kwargs["every"], fn.kwargs["width"]) == ("hrp1", 3, 1280)
    assert fn.kwargs["timeout_s"] == timeout

    put_cands(tmp_path)
    clock.t += 3600.0  # the run took an hour
    cands, status = remote.collect(s3, tmp_path, 300)
    assert status == "modal"
    assert cands is not None and len(cands) == 100 and cands[3] == [(3.0, 2.0, 0.5)]
    assert booked(redis)["j1"] == pytest.approx(
        (3600 + ballremote.BILLED_EXTRA_S) / 3600 * 1.31, abs=1e-3
    )
    remote.cancel()  # after collect: nothing more
    assert not fn.call.cancelled


def test_budget_refuses_and_books_nothing(tmp_path: Path) -> None:
    redis = fakeredis.FakeRedis()
    redis.hset(ballremote.BUDGET_KEY, "old", 18.0)
    fn = FakeFunction()
    with capture_logs() as logs:
        remote, why = run_start(settings(), FakeS3(tmp_path), redis, fn)
    assert (remote, why) == (None, "modal_budget")
    assert fn.kwargs == {} and booked(redis) == {"old": 18.0}
    assert any(e["event"] == "modal_budget_refused" for e in logs)
    # a short clip still fits
    remote, why = run_start(settings(), FakeS3(tmp_path), redis, fn, video_s=300.0)
    assert why == "modal"


def test_reservations_count_for_the_next_run(tmp_path: Path) -> None:
    redis = fakeredis.FakeRedis()
    s = settings(modal_budget_usd=5.0)
    assert run_start(s, FakeS3(tmp_path), redis, FakeFunction(), job="a")[1] == "modal"  # 2.8 USD
    assert run_start(s, FakeS3(tmp_path), redis, FakeFunction(), job="b")[1] == "modal_budget"


def test_unreachable_releases_the_reservation(tmp_path: Path) -> None:
    redis = fakeredis.FakeRedis()
    remote, why = run_start(
        settings(), FakeS3(tmp_path), redis, FakeFunction(error=ConnectionError("no"))
    )
    assert (remote, why) == (None, "modal_unreachable")
    assert booked(redis) == {}


def test_spawn_that_hangs_counts_as_unreachable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    monkeypatch.setattr(ballremote, "START_TIMEOUT_S", 0.2)
    gate = threading.Event()

    def slow(settings: JobSettings) -> Any:
        gate.wait(5)
        return FakeFunction()

    try:
        remote, why = run_start(settings(), FakeS3(tmp_path), fakeredis.FakeRedis(), slow)
    finally:
        gate.set()
    assert (remote, why) == (None, "modal_unreachable")


def test_unknown_length(tmp_path: Path) -> None:
    assert run_start(
        settings(), FakeS3(tmp_path), fakeredis.FakeRedis(), FakeFunction(), video_s=None
    )[1] == ("modal_unknown_length")


def test_no_redis_no_run(tmp_path: Path) -> None:
    class Broken:
        def pipeline(self) -> Any:
            raise ConnectionError("redis down")

    fn = FakeFunction()
    assert run_start(settings(), FakeS3(tmp_path), Broken(), fn)[1] == "modal_budget"
    assert fn.kwargs == {}


def test_timeout_cancels_and_books(tmp_path: Path) -> None:
    redis, clock = fakeredis.FakeRedis(), Clock()
    call = FakeCall(error=ModalTimeoutError("waited"))
    remote, _ = run_start(settings(), FakeS3(tmp_path), redis, FakeFunction(call), clock=clock)
    assert remote is not None
    clock.t += 1000.0  # the CPU part took 1000 s, the wait gets the rest of the deadline
    cands, status = remote.collect(FakeS3(tmp_path), tmp_path, 300)
    assert (cands, status) == (None, "modal_timeout")
    assert call.cancelled
    assert call.timeouts == [pytest.approx(5940.0 + ballremote.TIMEOUT_EXTRA_S - 1000.0)]
    assert booked(redis)["j1"] == pytest.approx(
        (1000 + ballremote.BILLED_EXTRA_S) / 3600 * 1.31, abs=1e-3
    )


def test_failed_run(tmp_path: Path) -> None:
    call = FakeCall(error=RuntimeError("container crashed"))
    remote, _ = run_start(settings(), FakeS3(tmp_path), fakeredis.FakeRedis(), FakeFunction(call))
    assert remote is not None
    assert remote.collect(FakeS3(tmp_path), tmp_path, 300) == (None, "modal_failed")
    assert not call.cancelled


def test_missing_file(tmp_path: Path) -> None:
    remote, _ = run_start(settings(), FakeS3(tmp_path), fakeredis.FakeRedis(), FakeFunction())
    assert remote is not None
    assert remote.collect(FakeS3(tmp_path), tmp_path, 300) == (None, "modal_failed")


@pytest.mark.parametrize(("frames", "model"), [(9000, "hrp1"), (300, "hr1")])
def test_file_of_another_video_or_net(tmp_path: Path, frames: int, model: str) -> None:
    remote, _ = run_start(settings(), FakeS3(tmp_path), fakeredis.FakeRedis(), FakeFunction())
    assert remote is not None
    put_cands(tmp_path, frames=frames, model=model)
    assert remote.collect(FakeS3(tmp_path), tmp_path, 300) == (None, "modal_mismatch")


def test_cancel_before_collect(tmp_path: Path) -> None:
    redis, clock = fakeredis.FakeRedis(), Clock()
    fn = FakeFunction()
    remote, _ = run_start(settings(), FakeS3(tmp_path), redis, fn, clock=clock)
    assert remote is not None
    clock.t += 120.0
    remote.cancel()
    assert fn.call.cancelled
    assert booked(redis)["j1"] == pytest.approx(
        (120 + ballremote.BILLED_EXTRA_S) / 3600 * 1.31, abs=1e-3
    )
    remote.cancel()  # twice: once only
    assert booked(redis)["j1"] == pytest.approx(
        (120 + ballremote.BILLED_EXTRA_S) / 3600 * 1.31, abs=1e-3
    )


def test_budget_alerts_when_a_share_is_crossed() -> None:
    redis = fakeredis.FakeRedis()
    guard = ballremote.BudgetGuard(redis, cap_usd=10.0, usd_per_hour=1.0)
    redis.hset(ballremote.BUDGET_KEY, "old", 6.0)
    with capture_logs() as logs:
        guard.reserve("j", 3600 * 3.5)
        guard.settle("j", 3600 * 1.0)  # 6 -> 7: crosses 66 %
        guard.reserve("k", 3600 * 3.0)
        guard.settle("k", 3600 * 3.0)  # 7 -> 10: crosses 100 %
    alerts = [e["share"] for e in logs if e["event"] == "modal_budget_alert"]
    assert alerts == [0.66, 1.0]
    assert guard.spent() == 10.0
