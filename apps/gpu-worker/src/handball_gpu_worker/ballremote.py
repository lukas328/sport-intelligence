"""The ball net on a remote GPU while this worker does the rest of the analysis
(docs/plans/modal-gpu.md, hybrid way).

`start` is called before the observation pass: it reserves the run's worst case in the budget,
signs a GET URL for the proxy and a PUT URL for `ball_cands.npz`, and spawns the Modal function
(app `HB_MODAL_APP`, function `HB_MODAL_FUNCTION`). The function decodes the proxy itself, runs
the net on every `modal_ball_every`-th frame and puts the candidates (`ballnet.save_ball_cands`).
After the pass `RemoteBall.collect` waits for the call, books its real time and returns the
checked candidates. Anything that goes wrong (no token, Modal unreachable, budget, timeout, a
failed run, a file that does not fit the video) returns a reason instead: the analysis then goes
on as it does without a GPU (`load_ball_net`), nothing is computed twice. `cancel` stops the
call when the analysis ends early.

Budget: one Redis hash (`BUDGET_KEY`, the Redis of the deployment keeps an append-only file)
holds per job the reserved worst case while it runs and its real cost after it. A run starts only
if everything booked plus its worst case stays within `modal_budget_usd`; the worst case is the
function's timeout at `modal_usd_per_hour`, so the cap holds even if a run hangs. A worker that
dies mid-run leaves its reservation (counted, never refunded by itself: the runbook says how to
clear it). The Modal workspace's own spending limit is the second line.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Protocol

import structlog

from handball_jobkit import TRANSFER, JobSettings
from handball_vision.ballnet import BallCandsError, Peak, load_ball_cands

log = structlog.get_logger()

BUDGET_KEY = "hb:modal:spend"  # hash: job id -> USD
ALERT_SHARES = (0.66, 1.0)  # a warning in the log when the booked total crosses these shares
TIMEOUT_EXTRA_S = 1800.0  # the call's limit: the video's length plus this (measured: 0.67 x)
BILLED_EXTRA_S = 60.0  # container start and image load, billed on top of the call's wall time
START_TIMEOUT_S = 30.0  # finding the function and spawning the call


class Call(Protocol):
    def get(self, timeout: float | None = None) -> Any: ...

    def cancel(self) -> Any: ...


class Spawner(Protocol):
    def spawn(self, **kwargs: Any) -> Call: ...


def modal_function(settings: JobSettings) -> Spawner:
    """The deployed Modal function (the client reads MODAL_TOKEN_ID / MODAL_TOKEN_SECRET)."""
    import modal

    fn: Spawner = modal.Function.from_name(
        settings.modal_app,
        settings.modal_function,
        environment_name=settings.modal_environment or None,
    )
    return fn


def budget_redis(settings: JobSettings) -> Any:
    from redis import Redis

    return Redis.from_url(settings.redis_url)


class BudgetGuard:
    def __init__(self, redis: Any, cap_usd: float, usd_per_hour: float) -> None:
        self.redis = redis
        self.cap = cap_usd
        self.rate = usd_per_hour

    def usd(self, seconds: float) -> float:
        return round(seconds / 3600 * self.rate, 4)

    def _total(self, values: dict[Any, Any], skip: str | None = None) -> float:
        return sum(
            float(v)
            for k, v in values.items()
            if (k.decode() if isinstance(k, bytes) else k) != skip
        )

    def spent(self) -> float:
        return round(self._total(self.redis.hgetall(BUDGET_KEY)), 4)

    def reserve(self, job_id: str, seconds: float) -> float | None:
        """Book the worst case of a run of `seconds`; None (nothing booked) if it would pass the
        cap. Atomic against other workers (WATCH on the hash)."""
        from redis.exceptions import WatchError

        cost = self.usd(seconds)
        while True:
            with self.redis.pipeline() as pipe:
                try:
                    pipe.watch(BUDGET_KEY)
                    booked = self._total(pipe.hgetall(BUDGET_KEY), skip=job_id)
                    if booked + cost > self.cap:
                        pipe.unwatch()
                        log.warning(
                            "modal_budget_refused",
                            job_id=job_id,
                            booked_usd=round(booked, 2),
                            run_usd=cost,
                            cap_usd=self.cap,
                        )
                        return None
                    pipe.multi()
                    pipe.hset(BUDGET_KEY, job_id, cost)
                    pipe.execute()
                    return cost
                except WatchError:
                    continue

    def release(self, job_id: str) -> None:
        """Drop the reservation of a run that never started."""
        self.redis.hdel(BUDGET_KEY, job_id)

    def settle(self, job_id: str, seconds: float) -> float:
        """Replace the reservation by the run's real cost; warn when this cost takes the total
        across one of `ALERT_SHARES` of the cap."""
        cost = self.usd(seconds)
        self.redis.hset(BUDGET_KEY, job_id, cost)
        after = self.spent()
        log.info("modal_booked", job_id=job_id, usd=cost, total_usd=after, cap_usd=self.cap)
        for share in ALERT_SHARES:
            if after - cost < share * self.cap <= after:
                log.warning("modal_budget_alert", share=share, total_usd=after, cap_usd=self.cap)
        return cost


class RemoteBall:
    def __init__(
        self,
        call: Call,
        guard: BudgetGuard,
        job_id: str,
        key: str,
        timeout_s: float,
        settings: JobSettings,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.call = call
        self.guard = guard
        self.job_id = job_id
        self.key = key
        self.settings = settings
        self.clock = clock
        self.started = clock()
        self.deadline = self.started + timeout_s
        self.done = False

    def _book(self) -> None:
        if not self.done:
            self.done = True
            self.guard.settle(self.job_id, self.clock() - self.started + BILLED_EXTRA_S)

    def collect(self, s3: Any, work: Path, frames: int) -> tuple[dict[int, list[Peak]] | None, str]:
        """Wait for the call (until its deadline), then fetch and check the candidates; (None,
        reason) on any failure."""
        try:
            try:
                info = self.call.get(timeout=max(1.0, self.deadline - self.clock()))
            except Exception as exc:
                timed_out = "timeout" in type(exc).__name__.lower()
                if timed_out:
                    self._cancel_call()
                log.warning("modal_ball_failed", job_id=self.job_id, error=repr(exc)[:300])
                return None, "modal_timeout" if timed_out else "modal_failed"
            self._book()
            path = work / Path(self.key).name
            s3.download_file(
                self.settings.s3_bucket_artifacts, self.key, str(path), Config=TRANSFER
            )
            cands = load_ball_cands(
                path,
                model=self.settings.modal_ball_model,
                every=max(1, self.settings.modal_ball_every),
                width=self.settings.modal_ball_width,
                frames=frames,
            )
            log.info("modal_ball_done", job_id=self.job_id, centres=len(cands), info=info)
            return cands, "modal"
        except BallCandsError as exc:
            log.warning("modal_ball_mismatch", job_id=self.job_id, error=str(exc))
            return None, "modal_mismatch"
        except Exception as exc:
            log.warning("modal_ball_fetch_failed", job_id=self.job_id, error=repr(exc)[:300])
            return None, "modal_failed"
        finally:
            self._book()

    def _cancel_call(self) -> None:
        try:
            self.call.cancel()
        except Exception as exc:
            log.warning("modal_cancel_failed", job_id=self.job_id, error=repr(exc)[:300])

    def cancel(self) -> None:
        """The analysis ended before `collect`: stop the call and book what it ran."""
        if self.done:
            return
        self._cancel_call()
        self._book()


def _bounded(fn: Callable[[], Any], timeout_s: float) -> Any:
    pool = ThreadPoolExecutor(1, thread_name_prefix="modal-start")
    try:
        return pool.submit(fn).result(timeout=timeout_s)
    finally:
        pool.shutdown(wait=False)


def start(
    settings: JobSettings,
    s3: Any,
    bucket: str,
    proxy_key: str,
    out_key: str,
    job_id: str,
    video_s: float | None,
    *,
    redis: Any = None,
    function: Callable[[JobSettings], Spawner] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[RemoteBall | None, str]:
    """Spawn the remote ball net for this video, or (None, reason): "off" when the backend is not
    "modal"; "modal_budget", "modal_unknown_length", "modal_unreachable" otherwise."""
    if settings.ball_backend != "modal":
        return None, "off"
    if not video_s:
        return None, "modal_unknown_length"
    redis = redis if redis is not None else budget_redis(settings)
    function = function or modal_function
    guard = BudgetGuard(redis, settings.modal_budget_usd, settings.modal_usd_per_hour)
    timeout_s = video_s + TIMEOUT_EXTRA_S
    try:
        if guard.reserve(job_id, timeout_s + BILLED_EXTRA_S) is None:
            return None, "modal_budget"
    except Exception as exc:
        log.warning("modal_budget_unavailable", job_id=job_id, error=repr(exc)[:300])
        return None, "modal_budget"
    expires = int(timeout_s + 600)
    try:
        video_url = s3.generate_presigned_url(
            "get_object", Params={"Bucket": bucket, "Key": proxy_key}, ExpiresIn=expires
        )
        put_url = s3.generate_presigned_url(
            "put_object",
            Params={"Bucket": settings.s3_bucket_artifacts, "Key": out_key},
            ExpiresIn=expires,
        )
        call = _bounded(
            lambda: function(settings).spawn(
                video_url=video_url,
                put_url=put_url,
                model=settings.modal_ball_model,
                every=max(1, settings.modal_ball_every),
                width=settings.modal_ball_width,
                timeout_s=timeout_s,
            ),
            START_TIMEOUT_S,
        )
    except Exception as exc:
        guard.release(job_id)
        log.warning("modal_unreachable", job_id=job_id, error=repr(exc)[:300])
        return None, "modal_unreachable"
    log.info("modal_ball_started", job_id=job_id, video_s=round(video_s), timeout_s=timeout_s)
    return RemoteBall(call, guard, job_id, out_key, timeout_s, settings, clock), "modal"
