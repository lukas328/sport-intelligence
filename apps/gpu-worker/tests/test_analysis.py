from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import httpx
import numpy as np
import pytest

from handball_gpu_worker import analysis
from handball_jobkit import JobSettings, Reporter
from handball_vision import geometry, goalcandidates, pipeline
from handball_vision.calibration import CalibrationError
from handball_vision.motion import CameraMotion
from handball_vision.synthetic import SyntheticConfig, SyntheticMatch

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


class FakeS3:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.downloads: list[str] = []

    def download_file(self, bucket: str, key: str, filename: str, Config: Any = None) -> None:  # noqa: N803
        self.downloads.append(key)
        shutil.copy(self.root / bucket / key, filename)

    def generate_presigned_url(self, op: str, Params: dict[str, str], ExpiresIn: int) -> str:  # noqa: N803
        return f"https://s3.test/{Params['Bucket']}/{Params['Key']}?{op}"

    def upload_file(
        self,
        filename: str,
        bucket: str,
        key: str,
        Config: Any = None,  # noqa: N803
        ExtraArgs: Any = None,  # noqa: N803
    ) -> None:
        dst = self.root / bucket / key
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(filename, dst)


@pytest.fixture(scope="module")
def synthetic(tmp_path_factory: pytest.TempPathFactory) -> tuple[SyntheticMatch, Path]:
    root = tmp_path_factory.mktemp("s3")
    (root / "videos" / "o/m/a").mkdir(parents=True)
    m = SyntheticMatch(SyntheticConfig(seconds=5))
    m.write(root / "videos" / "o/m/a/proxy.mp4")
    return m, root


def reporter() -> tuple[Reporter, list[dict[str, Any]]]:
    posts: list[dict[str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        posts.append(json.loads(req.content))
        return httpx.Response(200, json={})

    return Reporter(
        "http://api",
        "t",
        "j",
        analysis.STAGES,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    ), posts


KITS = {
    "home": "#2828c8",
    "home_gk": "#e6c828",
    "away": "#ebe6e6",
    "away_gk": "#3caa3c",
    "referee": "#191919",
}


def test_run_analysis(
    synthetic: tuple[SyntheticMatch, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _m, root = synthetic
    monkeypatch.setattr(analysis, "s3_client", lambda *a: FakeS3(root))
    rep, posts = reporter()
    res = analysis.run_analysis(
        "j",
        "o",
        "m",
        "a",
        "videos",
        "o/m/a/proxy.mp4",
        "o/m/a/",
        KITS,
        settings=JobSettings(work_dir=str(tmp_path)),
        reporter=rep,
    )
    assert posts[-1]["status"] == "succeeded"
    assert res["calibration"]["source"] == "heuristic"
    assert res["chunks"] == 1 and res["chunk_ms"] == 30000
    assert res["detector"] == "heuristic"
    chunk = np.frombuffer(
        (root / "artifacts/o/m/a/analysis/chunk_00000.bin").read_bytes(), "<f4"
    ).reshape(-1, 4)
    assert chunk[:, 0].max() < 5000 and (chunk[:, 2] > -3).all() and (chunk[:, 2] < 43).all()
    assert (root / "artifacts/o/m/a/analysis/tracks.parquet").exists()
    teams = {t["team"] for t in res["tracks"]}
    assert {"home", "away"} <= teams
    # physical load per track: 5 s of synthetic play, nobody runs a marathon
    longest = max(res["tracks"], key=lambda t: t["last_ms"] - t["first_ms"])
    assert 0 < longest["physical"]["distance_m"] < 50
    assert longest["physical"]["max_speed_ms"] < 10
    assert isinstance(res["formations"], list)
    # the hall image users click on, plus the motion cache for re-runs
    assert res["camera"] == "fixed" and res["needs_calibration"] is False
    assert res["panorama"] == {"width": 1280, "height": 720}
    assert (root / "artifacts/o/m/a/analysis/panorama.jpg").stat().st_size > 10_000
    assert (root / "artifacts/o/m/a/analysis/motion.npz").exists()


def test_manual_calibration_points(
    synthetic: tuple[SyntheticMatch, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    m, root = synthetic
    monkeypatch.setattr(analysis, "s3_client", lambda *a: FakeS3(root))
    court = [[0, 0], [40, 0], [40, 20], [0, 20]]
    img = geometry.apply(m.h, np.array(court)).tolist()
    pts = [{"image": i, "court": c} for i, c in zip(img, court, strict=True)]
    rep, _ = reporter()
    res = analysis.run_analysis(
        "j",
        "o",
        "m",
        "a",
        "videos",
        "o/m/a/proxy.mp4",
        "o/m/a/",
        KITS,
        calibration_points=pts,
        settings=JobSettings(work_dir=str(tmp_path)),
        reporter=rep,
    )
    assert res["calibration"]["source"] == "user_correction"
    assert res["calibration"]["reprojection_px"] < 0.01


def test_bad_points_report_failure(
    synthetic: tuple[SyntheticMatch, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = synthetic
    monkeypatch.setattr(analysis, "s3_client", lambda *a: FakeS3(root))
    rep, posts = reporter()
    pts: list[dict[str, list[float]]] = [{"image": [0.0, 0.0], "court": [0.0, 0.0]}] * 4
    with pytest.raises(Exception):  # noqa: B017
        analysis.run_analysis(
            "j",
            "o",
            "m",
            "a",
            "videos",
            "o/m/a/proxy.mp4",
            "o/m/a/",
            KITS,
            calibration_points=pts,
            settings=JobSettings(work_dir=str(tmp_path)),
            reporter=rep,
        )
    assert posts[-1]["status"] == "failed"


def test_failed_calibration_asks_the_user(
    synthetic: tuple[SyntheticMatch, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, root = synthetic
    monkeypatch.setattr(analysis, "s3_client", lambda *a: FakeS3(root))

    def no_court(*a: Any, **k: Any) -> Any:
        raise CalibrationError("no plausible court boundary")

    monkeypatch.setattr(pipeline, "calibrate_frames", no_court)
    rep, posts = reporter()
    res = analysis.run_analysis(
        "j",
        "o",
        "m",
        "a",
        "videos",
        "o/m/a/proxy.mp4",
        "o/m/a/",
        KITS,
        settings=JobSettings(work_dir=str(tmp_path)),
        reporter=rep,
    )
    assert posts[-1]["status"] == "succeeded"
    assert res["needs_calibration"] is True and res["calibration"] is None
    assert res["tracks"] == [] and res["chunks"] == 0
    assert res["calibration_error"] == "no plausible court boundary"
    assert (root / "artifacts/o/m/a/analysis/panorama.jpg").exists()


def test_points_on_the_hall_image_of_a_fixed_camera(
    synthetic: tuple[SyntheticMatch, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    m, root = synthetic
    s3 = FakeS3(root)
    monkeypatch.setattr(analysis, "s3_client", lambda *a: s3)
    court = [[0, 0], [40, 0], [40, 20], [0, 20], [20, 0]]
    img = geometry.apply(m.h, np.array(court)).tolist()
    pts = [{"image": i, "court": c} for i, c in zip(img, court, strict=True)]
    rep, _ = reporter()
    res = analysis.run_analysis(
        "j",
        "o",
        "m",
        "a",
        "videos",
        "o/m/a/proxy.mp4",
        "o/m/a/",
        KITS,
        calibration_points=pts,
        calibration_space="panorama",
        settings=JobSettings(work_dir=str(tmp_path)),
        reporter=rep,
    )
    assert res["calibration"]["source"] == "user_correction"
    assert res["calibration"]["image_size"] == [1280, 720]
    assert len(res["tracks"]) > 5


def test_panning_camera_with_points_on_the_panorama(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A moving camera whose court is marked on the panorama: the re-run reuses the motion."""
    root = tmp_path / "s3"
    (root / "videos/o/m/p").mkdir(parents=True)
    # play switches sides every 2.5 s: the camera pans over the whole court within 6 s
    m = SyntheticMatch(SyntheticConfig(seconds=6, pan=1.0, focal_px=900, phase_s=2.5, walls=True))
    truth = m.write(root / "videos/o/m/p/proxy.mp4")
    s3 = FakeS3(root)
    monkeypatch.setattr(analysis, "s3_client", lambda *a: s3)
    args = ("j", "o", "m", "p", "videos", "o/m/p/proxy.mp4", "o/m/p/", KITS)
    first = analysis.run_analysis(
        *args, settings=JobSettings(work_dir=str(tmp_path)), reporter=reporter()[0]
    )
    assert first["camera"] == "moving"
    motion = CameraMotion.load(root / "artifacts/o/m/p/analysis/motion.npz")
    assert first["panorama"] == {"width": motion.canvas_size[0], "height": motion.canvas_size[1]}
    # the user marks five court points on the panorama
    to_canvas = motion.frame_to_canvas(0)
    assert to_canvas is not None and truth[0].homography is not None
    court = [[0, 0], [40, 0], [40, 20], [0, 20], [20, 10]]
    img = geometry.apply(to_canvas @ truth[0].homography, np.array(court)).tolist()
    pts = [{"image": i, "court": c} for i, c in zip(img, court, strict=True)]
    s3.downloads.clear()
    res = analysis.run_analysis(
        *args,
        calibration_points=pts,
        calibration_space="panorama",
        settings=JobSettings(work_dir=str(tmp_path)),
        reporter=reporter()[0],
    )
    assert "o/m/p/analysis/motion.npz" in s3.downloads  # no second motion pass
    assert res["calibration"]["source"] == "user_correction"
    assert res["calibration"]["image_size"] == [motion.canvas_size[0], motion.canvas_size[1]]
    assert res["stats"]["camera"] == "moving"
    # positions agree with the ground truth
    rows = np.frombuffer(
        (root / "artifacts/o/m/p/analysis/chunk_00000.bin").read_bytes(), "<f4"
    ).reshape(-1, 4)
    fps = m.cfg.fps
    gt = {g.index: np.array([[o.x, o.y] for o in g.objects if o.label != "ball"]) for g in truth}
    dist = [
        float(np.min(np.linalg.norm(gt[round(t * fps / 1000)] - [x, y], axis=1)))
        for t, _, x, y in rows
        if round(t * fps / 1000) in gt
    ]
    assert float(np.median(dist)) < 0.6


class _Blind:
    """A learned detector that sees nobody (unusual footage)."""

    source = "model"
    model = "blind"

    def detect(self, frames: list[Any]) -> list[list[Any]]:
        return [[] for _ in frames]


def test_learned_detector_that_sees_nobody_falls_back_to_the_classical_path(
    synthetic: tuple[SyntheticMatch, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _m, root = synthetic
    monkeypatch.setattr(analysis, "s3_client", lambda *a: FakeS3(root))
    monkeypatch.setattr(analysis, "load_detector", lambda settings: _Blind())
    rep, posts = reporter()
    res = analysis.run_analysis(
        "j",
        "o",
        "m",
        "a",
        "videos",
        "o/m/a/proxy.mp4",
        "o/m/a/",
        KITS,
        settings=JobSettings(work_dir=str(tmp_path)),
        reporter=rep,
    )
    assert posts[-1]["status"] == "succeeded"
    assert res["detector"] == "heuristic" and res["needs_calibration"] is False


def test_learned_path_needs_calibration_then_reuses_observations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from handball_vision.detection import Detection

    root = tmp_path / "s3"
    (root / "videos" / "o/m/a").mkdir(parents=True)
    m = SyntheticMatch(SyntheticConfig(seconds=4))
    truth = m.write(root / "videos" / "o/m/a/proxy.mp4")
    boxes = {
        g.index: [Detection(*o.bbox, 0.9) for o in g.objects if o.label != "ball"] for g in truth
    }

    class Oracle:
        source = "model"
        model = "oracle"

        def __init__(self) -> None:
            self.n = 0

        def detect(self, frames: list[Any]) -> list[list[Any]]:
            out = [boxes.get(self.n, [])]
            self.n += 3
            return out

    s3 = FakeS3(root)
    monkeypatch.setattr(analysis, "s3_client", lambda *a: s3)
    monkeypatch.setattr(analysis, "load_detector", lambda settings: Oracle())
    # 4 s are too short for goal candidates: what the observation pass would give for a game
    seen: list[int] = []

    def fake_candidates(obs: Any, play: Any = None) -> dict[str, Any]:
        seen.append(len(obs.frames))
        return {"template": "t", "candidates": [{"t_ms": 4000, "rate": 1}]}

    monkeypatch.setattr(goalcandidates, "from_observations", fake_candidates)
    rep, _ = reporter()
    first = analysis.run_analysis(
        "j",
        "o",
        "m",
        "a",
        "videos",
        "o/m/a/proxy.mp4",
        "o/m/a/",
        KITS,
        settings=JobSettings(work_dir=str(tmp_path / "w1")),
        reporter=rep,
    )
    # synthetic goals are not striped: no trustworthy automatic court, the user marks it
    assert first["needs_calibration"] is True and first["detector"] == "model"
    # goal candidates need no court: they come with the request to mark it
    assert first["goal_candidates"]["candidates"] == [{"t_ms": 4000, "rate": 1}]
    assert (root / "artifacts/o/m/a/analysis/observations.npz").exists()
    # no overlay and no number reader: no clock, the ball is not gated
    assert (root / "artifacts/o/m/a/analysis/play.json").read_text() == "null"
    # the re-run with clicked corners reuses the stored observations (no second download)
    h = truth[0].homography if truth[0].homography is not None else None
    if h is None:
        from handball_vision.calibration import calibrate_frames

        h = calibrate_frames(
            pipeline.sample_frames(root / "videos" / "o/m/a/proxy.mp4", 8)
        ).homography
    corners = [(0.0, 0.0), (40.0, 0.0), (40.0, 20.0), (0.0, 20.0), (20.0, 0.0), (20.0, 20.0)]
    pts = [{"image": list(geometry.apply(h, np.array([c]))[0]), "court": list(c)} for c in corners]
    s3.downloads.clear()
    rep2, posts2 = reporter()
    second = analysis.run_analysis(
        "j",
        "o",
        "m",
        "a",
        "videos",
        "o/m/a/proxy.mp4",
        "o/m/a/",
        KITS,
        calibration_points=pts,
        calibration_space="panorama",
        settings=JobSettings(work_dir=str(tmp_path / "w2")),
        reporter=rep2,
    )
    assert posts2[-1]["status"] == "succeeded"
    assert "o/m/a/proxy.mp4" not in s3.downloads
    assert (
        second["needs_calibration"] is False
        and second["calibration"]["source"] == "user_correction"
    )
    assert len(second["tracks"]) >= 8
    assert second["goal_candidates"]["template"] == "t"
    assert "goal_candidates" not in second["stats"]  # sent on its own, not as a stat
    assert "goal_candidates" in second["timings_s"] and len(seen) == 2 and seen[0] > 0


def test_the_court_marked_while_running_is_taken_at_the_court_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hall image is stored and announced after the motion pass, before the observation
    pass; points the coach marks on it come back in the API's answer to the court stage report
    and are used there: no request to mark the court, no second run."""
    from handball_vision.calibration import calibrate_frames
    from handball_vision.detection import Detection

    root = tmp_path / "s3"
    (root / "videos" / "o/m/a").mkdir(parents=True)
    truth = SyntheticMatch(SyntheticConfig(seconds=4)).write(root / "videos" / "o/m/a/proxy.mp4")
    boxes = {
        g.index: [Detection(*o.bbox, 0.9) for o in g.objects if o.label != "ball"] for g in truth
    }
    s3 = FakeS3(root)
    hall_before_observe: list[bool] = []

    class Oracle:
        source = "model"
        model = "oracle"

        def __init__(self) -> None:
            self.n = 0

        def detect(self, frames: list[Any]) -> list[list[Any]]:
            if len(frames) == 1 and not hall_before_observe:  # the observation pass begins
                hall_before_observe.append(
                    (root / "artifacts/o/m/a/analysis/panorama.jpg").exists()
                )
            out = [boxes.get(self.n, [])]
            self.n += 3
            return out

    monkeypatch.setattr(analysis, "s3_client", lambda *a: s3)
    monkeypatch.setattr(analysis, "load_detector", lambda settings: Oracle())
    monkeypatch.setattr(
        goalcandidates, "from_observations", lambda obs, play=None: {"candidates": []}
    )
    h = truth[0].homography
    if h is None:
        h = calibrate_frames(
            pipeline.sample_frames(root / "videos" / "o/m/a/proxy.mp4", 8)
        ).homography
    corners = [(0.0, 0.0), (40.0, 0.0), (40.0, 20.0), (0.0, 20.0), (20.0, 0.0), (20.0, 20.0)]
    pts = [{"image": list(geometry.apply(h, np.array([c]))[0]), "court": list(c)} for c in corners]
    posts: list[dict[str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        posts.append(body)
        if body.get("stage") == "calibration" and "stages" in body:
            marked = {"points": pts, "space": "panorama", "frame_ms": 0}
            return httpx.Response(200, json={"status": "running", "court_points": marked})
        return httpx.Response(200, json={"status": "running", "court_points": None})

    rep = Reporter(
        "http://api",
        "t",
        "j",
        analysis.STAGES_LEARNED,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        heartbeat_s=None,
    )
    out = analysis.run_analysis(
        "j",
        "o",
        "m",
        "a",
        "videos",
        "o/m/a/proxy.mp4",
        "o/m/a/",
        KITS,
        settings=JobSettings(work_dir=str(tmp_path / "w")),
        reporter=rep,
    )
    views = [i for i, p in enumerate(posts) if p.get("view")]
    court = next(i for i, p in enumerate(posts) if p.get("stage") == "calibration")
    assert views and views[0] < court
    assert posts[views[0]]["view"]["panorama"]["width"] > 0
    assert hall_before_observe == [True]
    assert out["needs_calibration"] is False
    assert out["calibration"]["source"] == "user_correction"
    assert len(out["tracks"]) >= 8
    # without the motion pass first the hall image comes with the court stage, as before
    posts.clear()
    off = analysis.run_analysis(
        "j",
        "o",
        "m",
        "a",
        "videos",
        "o/m/a/proxy.mp4",
        "o/m/a/",
        KITS,
        settings=JobSettings(work_dir=str(tmp_path / "w2"), motion_first=False),
        reporter=rep,
    )
    assert not any(p.get("view") for p in posts)
    assert off["calibration"]["source"] == "user_correction"


@pytest.mark.parametrize(
    ("rosters", "expected"),
    [
        ({"home": [7, 14, 7], "away": [3], "away_gk": []}, {"home": {7, 14}, "away": {3}}),
        (None, None),  # older payloads without rosters
    ],
)
def test_rosters_reach_the_number_vote(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    rosters: dict[str, list[int]] | None,
    expected: dict[str, set[int]] | None,
) -> None:
    class StopError(Exception):
        pass

    class Detector:
        source = "model"
        model = "stub"

    class Motion:
        moving = False

        def background(self) -> Any:
            return np.zeros((20, 40, 3), np.uint8)

    class Obs:
        motion = Motion()

    seen: dict[str, Any] = {}

    def track(*args: Any, rosters: dict[str, set[int]] | None = None, **kw: Any) -> Any:
        seen["rosters"] = rosters
        raise StopError

    monkeypatch.setattr(analysis, "s3_client", lambda *a: FakeS3(tmp_path))
    monkeypatch.setattr(analysis, "load_detector", lambda settings: Detector())
    monkeypatch.setattr(analysis, "_cached_observations", lambda *a: Obs())
    monkeypatch.setattr(analysis, "_cached_overlay", lambda *a: None)
    monkeypatch.setattr(analysis, "_points_calibration", lambda *a: object())
    monkeypatch.setattr(analysis, "_store_view", lambda *a: None)
    monkeypatch.setattr("handball_vision.observe.track", track)
    rep, _ = reporter()
    with pytest.raises(StopError):
        analysis.run_analysis(
            "j",
            "o",
            "m",
            "a",
            "videos",
            "o/m/a/proxy.mp4",
            "o/m/a/",
            KITS,
            calibration_points=[{"image": [0, 0], "court": [0, 0]}],
            settings=JobSettings(work_dir=str(tmp_path / "w")),
            reporter=rep,
            rosters=rosters,
        )
    assert seen["rosters"] == expected


@pytest.mark.parametrize("referee", [None, "#ff6a13"])
def test_only_the_kits_sent_reach_tracking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, referee: str | None
) -> None:
    """The API sends a referee kit only when it is known (ADR 027 addendum); without one the
    tracking gets no referee colour and finds referees by appearance (roles.py)."""

    class StopError(Exception):
        pass

    class Detector:
        source = "model"
        model = "stub"

    class Motion:
        moving = False

        def background(self) -> Any:
            return np.zeros((20, 40, 3), np.uint8)

    class Obs:
        motion = Motion()

    seen: dict[str, Any] = {}

    def track(obs: Any, calib: Any, kits: dict[str, Any], *args: Any, **kw: Any) -> Any:
        seen["kits"] = kits
        raise StopError

    monkeypatch.setattr(analysis, "s3_client", lambda *a: FakeS3(tmp_path))
    monkeypatch.setattr(analysis, "load_detector", lambda settings: Detector())
    monkeypatch.setattr(analysis, "_cached_observations", lambda *a: Obs())
    monkeypatch.setattr(analysis, "_cached_overlay", lambda *a: None)
    monkeypatch.setattr(analysis, "_points_calibration", lambda *a: object())
    monkeypatch.setattr(analysis, "_store_view", lambda *a: None)
    monkeypatch.setattr("handball_vision.observe.track", track)
    kits = {k: v for k, v in KITS.items() if k != "referee"}
    if referee:
        kits["referee"] = referee
    rep, _ = reporter()
    with pytest.raises(StopError):
        analysis.run_analysis(
            "j",
            "o",
            "m",
            "a",
            "videos",
            "o/m/a/proxy.mp4",
            "o/m/a/",
            kits,
            calibration_points=[{"image": [0, 0], "court": [0, 0]}],
            settings=JobSettings(work_dir=str(tmp_path / "w")),
            reporter=rep,
        )
    expected = {"home", "home_gk", "away", "away_gk"} | ({"referee"} if referee else set())
    assert set(seen["kits"]) == expected
    if referee:
        assert seen["kits"]["referee"] == (0x13, 0x6A, 0xFF)  # BGR


def test_hall_reference_with_most_floor_matches_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Earlier videos of the same hall: a missing hall image or another camera position is
    skipped (and recorded), the reference with most floor matches gives the court."""
    import cv2

    from handball_vision import hallmatch
    from handball_vision.calibration import Calibration

    root = tmp_path / "s3"
    for name in ("b", "c"):
        (root / "artifacts" / name / "analysis").mkdir(parents=True)
        cv2.imwrite(
            str(root / "artifacts" / name / "analysis" / "panorama.jpg"),
            np.full((20, 40, 3), 9 if name == "b" else 7, np.uint8),
        )
    calls: list[int] = []

    def register(reference: Any, court: Any, image: Any) -> Any:
        calls.append(int(reference[0, 0, 0]))
        if reference[0, 0, 0] == 7:
            raise CalibrationError("not the same hall or camera position (3 matches)")
        calib = Calibration(np.asarray(court), 1.0, 0.5, "heuristic", (40, 20))
        return hallmatch.HallMatch(calib, 80, 40, 120, "same_place", 0.5)

    monkeypatch.setattr(hallmatch, "register", register)
    refs: list[dict[str, Any]] = [
        {"video_id": "a", "panorama_key": "a/analysis/panorama.jpg", "homography": np.eye(3)},
        {"video_id": "c", "panorama_key": "c/analysis/panorama.jpg", "homography": np.eye(3)},
        {
            "video_id": "b",
            "panorama_key": "b/analysis/panorama.jpg",
            "homography": (np.eye(3) * 2).tolist(),
            "hall": "Halle Moosgarten",
        },
    ]
    tried: list[dict[str, Any]] = []
    found = analysis._hall_calibration(
        FakeS3(root), "artifacts", np.zeros((20, 40, 3), np.uint8), refs, tmp_path, tried
    )
    assert found is not None
    calib, info = found
    assert calib.homography[0, 0] == 2
    assert info["method"] == "hall" and info["reference_video_id"] == "b"
    assert info["hall"] == "Halle Moosgarten" and info["floor_inliers"] == 40
    assert [t["video_id"] for t in tried] == ["a", "c", "b"]
    assert tried[0]["error"] == "the earlier hall image is missing"
    assert "not the same hall" in tried[1]["error"]
    assert calls == [7, 9]


def test_no_fitting_hall_reference_leaves_the_automatic_court(tmp_path: Path) -> None:
    tried: list[dict[str, Any]] = []
    refs = [{"video_id": "a", "panorama_key": "a/analysis/panorama.jpg", "homography": np.eye(3)}]
    hall = np.zeros((20, 40, 3), np.uint8)
    assert analysis._hall_calibration(FakeS3(tmp_path), "x", hall, refs, tmp_path, tried) is None
    assert tried == [{"video_id": "a", "error": "the earlier hall image is missing"}]
    assert analysis._hall_calibration(FakeS3(tmp_path), "x", hall, [], tmp_path, tried) is None


@pytest.mark.parametrize("fits", [True, False])
def test_an_earlier_court_of_the_hall_comes_before_the_automatic_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fits: bool
) -> None:
    """A fresh analysis with hall references: the court carried over from the earlier video
    is used when it fits; otherwise the automatic court decides and the attempts are reported
    (here it fails too, so the coach is asked for the points)."""
    from handball_vision import observe as learned
    from handball_vision.calibration import Calibration
    from handball_vision.detection import Detection

    class StopError(Exception):
        pass

    person = Detection(0, 0, 10, 30, 0.9)

    class Detector:
        source = "model"
        model = "stub"

        def detect(self, frames: list[Any]) -> list[list[Any]]:
            return [[person] * 4 for _ in frames]

    class Motion:
        moving = False
        stats: ClassVar[dict[str, float]] = {}

        def background(self) -> Any:
            return np.zeros((20, 40, 3), np.uint8)

    class Frame:
        people = [person] * 4

    class Obs:
        motion = Motion()
        frames = [Frame()] * 5
        fps = 25.0
        timings_s: ClassVar[dict[str, float]] = {}

    carried = Calibration(np.eye(3), 1.0, 0.4, "heuristic", (40, 20))
    seen: dict[str, Any] = {}

    def hall_calibration(s3: Any, bucket: str, hall: Any, refs: Any, work: Any, tried: Any) -> Any:
        seen["refs"] = refs
        if fits:
            tried.append({"video_id": "v1", "floor_inliers": 50})
            return carried, {"method": "hall", "reference_video_id": "v1"}
        tried.append({"video_id": "v1", "error": "not the same hall or camera position"})
        return None

    def auto(obs: Any, hall: Any) -> Any:
        seen["auto"] = True
        raise CalibrationError("the camera sees the floor too flatly", "flat_view")

    def track(obs: Any, calib: Any, *args: Any, **kw: Any) -> Any:
        seen["calib"] = calib
        raise StopError

    monkeypatch.setattr(analysis, "s3_client", lambda *a: FakeS3(tmp_path))
    monkeypatch.setattr(analysis, "load_detector", lambda settings: Detector())
    monkeypatch.setattr(analysis, "sample_frames", lambda *a: [np.zeros((20, 40, 3))] * 12)
    monkeypatch.setattr(analysis, "_open", lambda *a: (None, None, 25.0, 100))
    monkeypatch.setattr(analysis, "load_number_reader", lambda settings: None)
    monkeypatch.setattr(analysis, "upload_dir_files", lambda *a: None)
    monkeypatch.setattr(analysis, "_store_view", lambda *a: None)
    monkeypatch.setattr(analysis, "_hall_calibration", hall_calibration)
    monkeypatch.setattr(analysis, "goal_candidates", lambda obs, play=None: None)
    monkeypatch.setattr(learned, "motion_pass", lambda *a, **kw: Obs.motion)
    monkeypatch.setattr(learned, "observe", lambda *a, **kw: Obs())
    monkeypatch.setattr(learned, "save_observations", lambda *a: None)
    monkeypatch.setattr(learned, "auto_calibrate", auto)
    monkeypatch.setattr(learned, "track", track)
    (tmp_path / "videos" / "o/m/a").mkdir(parents=True)
    (tmp_path / "videos" / "o/m/a/proxy.mp4").write_bytes(b"x")
    refs = [{"video_id": "v1", "panorama_key": "o/m/v1/analysis/panorama.jpg"}]
    rep, _ = reporter()

    def call() -> dict[str, Any]:
        return analysis.run_analysis(
            "j",
            "o",
            "m",
            "a",
            "videos",
            "o/m/a/proxy.mp4",
            "o/m/a/",
            KITS,
            settings=JobSettings(work_dir=str(tmp_path / "w")),
            reporter=rep,
            hall_references=refs,
        )

    if fits:
        with pytest.raises(StopError):
            call()
        assert seen["calib"] is carried and "auto" not in seen
    else:
        res = call()
        assert res["needs_calibration"] is True and seen["auto"] is True
        assert res["calibration_info"] == {
            "reason": "flat_view",
            "hall_tried": [{"video_id": "v1", "error": "not the same hall or camera position"}],
        }
    assert seen["refs"] == refs


def test_shirt_numbers_on_a_cpu_only_when_the_match_asks(monkeypatch: pytest.MonkeyPatch) -> None:
    reader = object()
    monkeypatch.setattr(analysis, "_has_cuda", lambda: False)
    assert analysis.shirt_numbers(reader, True) == "on"  # type: ignore[arg-type]
    assert analysis.shirt_numbers(reader, False) == "off_cpu"  # type: ignore[arg-type]
    assert analysis.shirt_numbers(None, True) == "no_model"
    monkeypatch.setattr(analysis, "_has_cuda", lambda: True)
    assert analysis.shirt_numbers(reader, False) == "on"  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("wanted", "gpu", "status"),
    [(False, False, "off_cpu"), (True, False, "on"), (False, True, "on")],
)
def test_without_shirt_numbers_the_hall_board_still_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wanted: bool, gpu: bool, status: str
) -> None:
    """A CPU worker and a match that did not ask for the players: the observation gets no
    number reader, the hall scoreboard keeps it (it reads the score with the same models)."""
    from handball_vision import observe as learned
    from handball_vision.detection import Detection

    person = Detection(0, 0, 10, 30, 0.9)

    class Detector:
        source = "model"
        model = "stub"

        def detect(self, frames: list[Any]) -> list[list[Any]]:
            return [[person] * 4 for _ in frames]

    class Motion:
        moving = False
        stats: ClassVar[dict[str, float]] = {}

        def background(self) -> Any:
            return np.zeros((20, 40, 3), np.uint8)

    class Frame:
        people = [person] * 4

    class Obs:
        motion = Motion()
        frames = [Frame()] * 5
        fps = 25.0
        timings_s: ClassVar[dict[str, float]] = {}

    reader = object()
    seen: dict[str, Any] = {}

    class Board:
        def __init__(self, numbers: Any, *a: Any, **kw: Any) -> None:
            seen["board"] = numbers

        def add(self, *a: Any) -> None:
            pass

        def summary(self) -> dict[str, Any]:
            return {"readings": 0, "goals": []}

    def observe(*a: Any, **kw: Any) -> Any:
        seen["numbers"] = kw.get("numbers")
        return Obs()

    def auto(obs: Any, hall: Any) -> Any:
        raise CalibrationError("the camera sees the floor too flatly", "flat_view")

    monkeypatch.setattr(analysis, "s3_client", lambda *a: FakeS3(tmp_path))
    monkeypatch.setattr(analysis, "load_detector", lambda settings: Detector())
    monkeypatch.setattr(analysis, "sample_frames", lambda *a: [np.zeros((20, 40, 3))] * 12)
    monkeypatch.setattr(analysis, "_open", lambda *a: (None, None, 25.0, 100))
    monkeypatch.setattr(analysis, "load_number_reader", lambda settings: reader)
    monkeypatch.setattr(analysis, "_has_cuda", lambda: gpu)
    monkeypatch.setattr(analysis, "HallBoardReader", Board)
    monkeypatch.setattr(analysis, "clock_play", lambda *a: None)
    monkeypatch.setattr(analysis, "upload_dir_files", lambda *a: None)
    monkeypatch.setattr(analysis, "_store_view", lambda *a: None)
    monkeypatch.setattr(analysis, "goal_candidates", lambda obs, play=None: None)
    monkeypatch.setattr(learned, "motion_pass", lambda *a, **kw: Obs.motion)
    monkeypatch.setattr(learned, "observe", observe)
    monkeypatch.setattr(learned, "save_observations", lambda *a: None)
    monkeypatch.setattr(learned, "auto_calibrate", auto)
    (tmp_path / "videos" / "o/m/a").mkdir(parents=True)
    (tmp_path / "videos" / "o/m/a/proxy.mp4").write_bytes(b"x")
    rep, _ = reporter()
    res = analysis.run_analysis(
        "j",
        "o",
        "m",
        "a",
        "videos",
        "o/m/a/proxy.mp4",
        "o/m/a/",
        KITS,
        settings=JobSettings(work_dir=str(tmp_path / "w")),
        reporter=rep,
        player_numbers=wanted,
    )
    assert res["stats"]["numbers_status"] == status
    assert seen["numbers"] is (reader if status == "on" else None)
    assert seen["board"] is reader


def test_clock_play_from_overlay_or_hall_board() -> None:
    run = [(t * 1000, 100 + t) for t in range(0, 60, 5)] + [
        (t * 1000, 160) for t in range(60, 120, 5)
    ]
    reader = SimpleNamespace(clocks=run)
    play = analysis.clock_play(reader, None)  # type: ignore[arg-type]
    assert play == {"source": "overlay", "clock_readings": 24, "intervals_ms": [[0, 60_000]]}
    assert analysis.play_intervals(play) == [(0, 60_000)]
    readings = [SimpleNamespace(t_ms=t, clock_s=c) for t, c in run] + [
        SimpleNamespace(t_ms=130_000, clock_s=None)
    ]
    board = SimpleNamespace(readings=readings)
    found = analysis.clock_play(None, board)  # type: ignore[arg-type]
    assert found is not None and found["source"] == "hall_scoreboard"
    assert found["clock_readings"] == 24
    # nothing read, or a clock that never ran: no gating
    assert analysis.clock_play(None, None) is None
    assert analysis.clock_play(SimpleNamespace(clocks=[]), None) is None  # type: ignore[arg-type]
    assert analysis.play_intervals(None) is None
    assert analysis.play_intervals({"intervals_ms": []}) is None


def test_stored_clock_play_reaches_tracking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A re-run with clicked points takes the clock stretches of the observation pass."""

    class StopError(Exception):
        pass

    class Detector:
        source = "model"
        model = "stub"

    class Motion:
        moving = False

        def background(self) -> Any:
            return np.zeros((20, 40, 3), np.uint8)

    class Obs:
        motion = Motion()

    seen: dict[str, Any] = {}

    def track(*args: Any, play: list[tuple[int, int]] | None = None, **kw: Any) -> Any:
        seen["play"] = play
        raise StopError

    def cached(*a: Any) -> dict[str, Any] | None:
        return {"intervals_ms": [[1000, 9000], [12_000, 20_000]]} if a[-1] == "play.json" else None

    monkeypatch.setattr(analysis, "s3_client", lambda *a: FakeS3(tmp_path))
    monkeypatch.setattr(analysis, "load_detector", lambda settings: Detector())
    monkeypatch.setattr(analysis, "_cached_observations", lambda *a: Obs())
    monkeypatch.setattr(analysis, "_cached_json", cached)
    monkeypatch.setattr(analysis, "_points_calibration", lambda *a: object())
    monkeypatch.setattr(analysis, "_store_view", lambda *a: None)
    monkeypatch.setattr("handball_vision.observe.track", track)
    rep, _ = reporter()
    with pytest.raises(StopError):
        analysis.run_analysis(
            "j",
            "o",
            "m",
            "a",
            "videos",
            "o/m/a/proxy.mp4",
            "o/m/a/",
            KITS,
            calibration_points=[{"image": [0, 0], "court": [0, 0]}],
            settings=JobSettings(work_dir=str(tmp_path / "w")),
            reporter=rep,
        )
    assert seen["play"] == [(1000, 9000), (12_000, 20_000)]


def test_side_hint_reaches_the_event_baseline() -> None:
    """The second half in a file of its own: the side the API knows goes to the event baseline
    (Q-VIDEO-PARTS)."""
    from handball_vision.events import EventResult

    seen: list[str | None] = []

    class Result:
        def detect_events(self, side_hint: str | None = None) -> EventResult:
            seen.append(side_hint)
            return EventResult([], [], [(0, side_hint or "left")], [])

    payload = analysis.events_payload(Result(), "right")  # type: ignore[arg-type]
    assert seen == ["right"]
    assert payload["sides"] == [{"from_ms": 0, "home_defends": "right"}]
    analysis.events_payload(Result())  # type: ignore[arg-type]
    assert seen == ["right", None]


@pytest.fixture(autouse=True)
def _cuda_for_model_loaders(monkeypatch: pytest.MonkeyPatch) -> None:
    """The model loader tests run as if CUDA were there; the GPU rule has its own test."""
    monkeypatch.setattr(analysis, "_has_cuda", lambda: True)


def _tiny_ball_net(path: Path) -> Path:
    import onnx
    from onnx import TensorProto, helper

    x = helper.make_tensor_value_info("frames", TensorProto.FLOAT, ["n", 9, "h", "w"])
    y = helper.make_tensor_value_info("heatmap", TensorProto.FLOAT, ["n", 1, "h4", "w4"])
    nodes = [
        helper.make_node("ReduceMean", ["frames"], ["m"], axes=[1], keepdims=1),
        helper.make_node("AveragePool", ["m"], ["heatmap"], kernel_shape=[4, 4], strides=[4, 4]),
    ]
    model = helper.make_model(
        helper.make_graph(nodes, "tiny", [x], [y]), opset_imports=[helper.make_opsetid("", 17)]
    )
    model.ir_version = 8
    onnx.save(model, str(path))
    return path


def test_ball_net_switch(tmp_path: Path) -> None:
    """HB_BALL_MODEL: empty or a missing file keeps the YOLOX ball path; installed files load the
    ball net(s) (two = ensemble, one = single net), and the result names the path it used."""
    assert analysis.load_ball_net(JobSettings(ball_model="")) == (None, "off")
    missing = JobSettings(ball_model=str(tmp_path / "missing.onnx"))
    assert analysis.load_ball_net(missing) == (None, "missing")
    hr1 = _tiny_ball_net(tmp_path / "hr1.onnx")
    hrp1 = _tiny_ball_net(tmp_path / "hrp1.onnx")
    both = f"{hr1}, {hrp1}"
    net, status = analysis.load_ball_net(JobSettings(ball_model=both))
    assert status == "ok" and net is not None and len(net.sessions) == 2
    single, _ = analysis.load_ball_net(JobSettings(ball_model=str(hrp1)))
    assert single is not None and len(single.sessions) == 1
    # one of two files missing: no half ensemble, the old path stays
    part = f"{hr1},{tmp_path / 'nope.onnx'}"
    assert analysis.load_ball_net(JobSettings(ball_model=part))[0] is None
    # a local file with a wrong checksum is not used
    bad = JobSettings(ball_model=str(hr1), ball_model_sha256="0" * 64)
    assert analysis.load_ball_net(bad) == (None, "sha_mismatch")
    settings = JobSettings(ball_model=both)
    empty: Any = SimpleNamespace(ball_cands={})
    with_cands: Any = SimpleNamespace(ball_cands={3: [(1.0, 2.0, 0.5)]})
    assert analysis._ball_version(empty, settings) == "yolox"
    assert analysis._ball_version(with_cands, settings) == "hr1+hrp1"


class _BucketS3:
    """download_file from a dict bucket/key -> local file; counts downloads."""

    def __init__(self, objects: dict[tuple[str, str], Path]) -> None:
        self.objects = objects
        self.downloads = 0

    def download_file(self, bucket: str, key: str, dest: str, Config: Any = None) -> None:  # noqa: N803
        if (bucket, key) not in self.objects:
            raise FileNotFoundError(key)
        self.downloads += 1
        shutil.copyfile(self.objects[(bucket, key)], dest)


def test_ball_net_from_bucket_with_checksum(tmp_path: Path) -> None:
    src = _tiny_ball_net(tmp_path / "src.onnx")
    sha = analysis._sha256(src)
    key = f"models/ball/ball_hrp1-{sha[:12]}.onnx"
    s3 = _BucketS3({("artifacts", key): src})
    cache = tmp_path / "cache"
    ok = JobSettings(ball_model=key, ball_model_sha256=sha, ball_cache_dir=str(cache))
    net, status = analysis.load_ball_net(ok, s3)
    assert status == "ok" and net is not None
    # cached: the second job does not download again
    assert analysis.load_ball_net(ok, s3)[1] == "ok"
    assert s3.downloads == 1
    # wrong checksum: nothing kept, old path
    wrong = JobSettings(
        ball_model=key,
        ball_model_sha256="f" * 64,
        ball_cache_dir=str(cache),
    )
    assert analysis.load_ball_net(wrong, s3) == (None, "sha_mismatch")
    assert not list(cache.glob("ffffffffffff-*"))
    # a bucket key needs its checksum; an unknown key falls back
    nosha = JobSettings(ball_model=key)
    assert analysis.load_ball_net(nosha, s3) == (None, "sha_missing")
    nokey = JobSettings(ball_model="models/ball/x.onnx", ball_model_sha256=sha)
    assert analysis.load_ball_net(nokey, s3) == (None, "missing")


def test_ball_path_file(tmp_path: Path) -> None:
    rows = np.array([[0.0, 100.0, 200.0, 0.9], [40.0, 104.0, 199.0, 0.8]], np.float32)
    result: Any = SimpleNamespace(ball_rows=rows)
    assert analysis.write_ball_path(result, tmp_path) == 2
    back = np.frombuffer((tmp_path / "ball.bin").read_bytes(), "<f4").reshape(-1, 4)
    assert np.array_equal(back, rows)
    none: Any = SimpleNamespace(ball_rows=None)
    assert analysis.write_ball_path(none, tmp_path / "x") == 0


def test_ball_summary_for_the_job_log() -> None:
    play = {
        "source": "hall_scoreboard",
        "clock_readings": 13,
        "intervals_ms": [[0, 60_000], [90_000, 144_000]],
    }
    assert analysis.ball_summary("ok", 750, 7500, play) == {
        "ball_model_status": "ok",
        "ball_path_points": 750,
        "ball_path_coverage": 0.1,
        "clock_play_s": 114.0,
        "clock_readings": 13,
    }
    # no court (needs_calibration): no path, the clock still counts
    assert analysis.ball_summary("cpu_test", 0, 0, play)["clock_play_s"] == 114.0
    none = analysis.ball_summary("off", 0, 0, None)
    assert none["ball_path_coverage"] is None and none["clock_play_s"] is None


def test_ball_coverage_counts_video_frames() -> None:
    """The ball path has a row per video frame; the tracking result counts detection frames
    (every 3rd), so the coverage was against the wrong count and went above 1 (staging run
    90c0bf9a: 4,810 ball rows on 4,000 detection frames of a 12,000-frame video)."""
    frames = [SimpleNamespace(index=i) for i in range(0, 12_000, 3)]
    obs: Any = SimpleNamespace(total=12_000, frames=frames)
    assert analysis.video_frames(obs) == 12_000
    coverage = analysis.ball_summary("ok", 4810, analysis.video_frames(obs), None)
    assert coverage["ball_path_coverage"] == 0.401
    # observations stored before the fix kept the last frame index in `total`
    old: Any = SimpleNamespace(total=11_999, frames=[*frames, SimpleNamespace(index=11_999)])
    assert analysis.video_frames(old) == 12_000
    empty: Any = SimpleNamespace(total=0, frames=[])
    assert analysis.video_frames(empty) == 0


def test_reid_and_role_models_from_bucket_or_file(tmp_path: Path) -> None:
    """HB_REID_MODEL / HB_ROLE_MODEL: the image default without the file stays off; a bucket key
    with its checksum is fetched and loaded; a wrong checksum is not used."""
    src = _tiny_ball_net(tmp_path / "reid_src.onnx")  # any ONNX model loads for this check
    sha = analysis._sha256(src)
    key = f"models/reid/reid-{sha[:12]}.onnx"
    s3 = _BucketS3({("artifacts", key): src})
    cache = str(tmp_path / "cache")
    default = JobSettings(reid_model="/models/reid.onnx", role_model="/models/roles.onnx")
    assert analysis.load_embedder(default) == (None, "missing")
    assert analysis.load_role_classifier(default) == (None, "missing")
    ok = JobSettings(reid_model=key, reid_model_sha256=sha, ball_cache_dir=cache)
    emb, status = analysis.load_embedder(ok, s3)
    assert status == "ok" and emb is not None
    roles = JobSettings(role_model=key, role_model_sha256=sha, ball_cache_dir=cache)
    clf, status = analysis.load_role_classifier(roles, s3)
    assert status == "ok" and clf is not None
    assert s3.downloads == 1  # the same file from the cache
    bad = JobSettings(reid_model=key, reid_model_sha256="0" * 64, ball_cache_dir=cache)
    assert analysis.load_embedder(bad, s3) == (None, "sha_mismatch")


def test_ball_net_and_reid_need_a_gpu_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without CUDA the ball nets and ReID stay off; HB_BALL_ALLOW_CPU=1 lets the ball nets (not
    ReID: 56 % of the CPU analysis time, product audit 2026-11) run on a CPU for videos of at most
    HB_BALL_MAX_MINUTES (a whole game on a CPU worker would take days)."""
    net = _tiny_ball_net(tmp_path / "hr1.onnx")
    monkeypatch.setattr(analysis, "_has_cuda", lambda: False)
    assert analysis.load_ball_net(JobSettings(ball_model=str(net)), None, 60) == (None, "no_gpu")
    assert analysis.load_embedder(JobSettings(reid_model=str(net)), None, 60) == (None, "no_gpu")
    cpu = JobSettings(ball_model=str(net), reid_model=str(net), ball_allow_cpu=True)
    assert analysis.load_ball_net(cpu, None, 120)[1] == "ok"
    assert analysis.load_embedder(cpu, None, 120) == (None, "no_gpu")
    assert analysis.load_ball_net(cpu, None, 721) == (None, "too_long_for_cpu")
    assert analysis.load_embedder(cpu, None, 3600) == (None, "no_gpu")
    assert analysis.load_ball_net(cpu, None, None) == (None, "too_long_for_cpu")
    longer = JobSettings(ball_model=str(net), ball_allow_cpu=True, ball_max_minutes=20)
    assert analysis.load_ball_net(longer, None, 1100)[1] == "ok"
    narrow = JobSettings(ball_model=str(net), ball_allow_cpu=True, ball_width=960)
    loaded = analysis.load_ball_net(narrow, None, 60)[0]
    assert loaded is not None and loaded.width == 960
    assert analysis.load_ball_net(JobSettings(ball_model=""))[1] == "off"
    monkeypatch.setattr(analysis, "_has_cuda", lambda: True)
    assert analysis.load_ball_net(JobSettings(ball_model=str(net)), None, 3600)[1] == "ok"
    assert analysis.load_embedder(JobSettings(reid_model=str(net)))[1] == "ok"


def test_videos_over_the_environment_limit_end_as_too_long() -> None:
    """HB_ANALYSIS_MAX_MINUTES (the GPU test phase: 15): longer videos fail at once with a reason
    the API maps to «too_long»; 0 means no limit, an unknown length is let through."""
    limited = JobSettings(analysis_max_minutes=15)
    analysis._check_length(limited, 15 * 60)
    analysis._check_length(limited, None)
    analysis._check_length(JobSettings(), 3 * 3600)
    with pytest.raises(analysis.TooLongError, match=r"too long for this environment: 41\.0 min"):
        analysis._check_length(limited, 41 * 60)


def _panning(frames: int) -> CameraMotion:
    """A camera turning 0.2 degrees per frame around the vertical axis, one frame not placed."""
    size = (640, 360)
    rots: list[Any] = []
    for i in range(frames):
        a = np.radians(0.2 * i)
        rots.append(np.array([[np.cos(a), 0, -np.sin(a)], [0, 1, 0], [np.sin(a), 0, np.cos(a)]]))
    rots[3] = None
    return CameraMotion(
        size,
        True,
        rots,
        [600.0] * frames,
        canvas_f=600.0,
        canvas_c=(900.0, 180.0),
        canvas_size=(1800, 360),
    )


def test_view_chunks_map_the_hall_image_into_each_frame(tmp_path: Path) -> None:
    fps = 25.0
    motion = _panning(int(fps * 40))  # 40 s: two chunks
    assert analysis.write_view_chunks(motion, fps, tmp_path) == 2
    rows = np.frombuffer((tmp_path / "view_00000.bin").read_bytes(), "<f4").reshape(-1, 10)
    later = np.frombuffer((tmp_path / "view_00001.bin").read_bytes(), "<f4").reshape(-1, 10)
    assert rows[0, 0] == 0 and rows[-1, 0] < analysis.CHUNK_MS <= later[0, 0]
    assert 3 * 40 not in rows[:, 0]  # the frame the motion pass could not place is left out
    assert len(rows) + len(later) == len(motion) - 1
    # each row is canvas -> frame of its frame, scaled to h22 = 1: a hall point lands where the
    # motion model puts it in that frame
    for row in (rows[0], rows[200], later[-1]):
        i = round(row[0] * fps / 1000)
        expect = motion.canvas_to_frame(i)
        assert expect is not None
        h = row[1:].reshape(3, 3).astype(np.float64)
        assert h[2, 2] == pytest.approx(1.0)
        p = np.array([1000.0, 200.0, 1.0])
        got, want = h @ p, expect @ p
        assert got[:2] / got[2] == pytest.approx(want[:2] / want[2], abs=0.05)


def test_view_chunks_only_for_a_moving_camera(tmp_path: Path) -> None:
    fixed = CameraMotion.fixed((640, 360), 100)
    assert analysis.write_view_chunks(fixed, 25.0, tmp_path) == 0
    assert not list(tmp_path.glob("view_*.bin"))
    assert analysis._view_meta(0, fixed) == {}
    assert analysis._view_meta(2, _panning(10)) == {"view_chunks": 2, "frame_size": [640, 360]}


@pytest.mark.parametrize("budget", [20.0, 0.0])
def test_ball_net_on_modal_or_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, budget: float
) -> None:
    """HB_BALL_BACKEND=modal: the remote net's candidates go into the observations (and the ball
    path); refused by the budget, the analysis runs as before (no ball net on this CPU)."""
    import fakeredis

    from handball_gpu_worker import ballremote
    from handball_vision.ballnet import save_ball_cands
    from handball_vision.detection import Detection
    from handball_vision.video_io import _open

    root = tmp_path / "s3"
    (root / "videos" / "o/m/a").mkdir(parents=True)
    m = SyntheticMatch(SyntheticConfig(seconds=4))
    truth = m.write(root / "videos" / "o/m/a/proxy.mp4")
    boxes = {
        g.index: [Detection(*o.bbox, 0.9) for o in g.objects if o.label != "ball"] for g in truth
    }

    class Oracle:
        source = "model"
        model = "oracle"

        def __init__(self) -> None:
            self.n = 0

        def detect(self, frames: list[Any]) -> list[list[Any]]:
            out = [boxes.get(self.n, [])]
            self.n += 3
            return out

    _, _, fps, total = _open(root / "videos" / "o/m/a/proxy.mp4")
    spawned: list[dict[str, Any]] = []

    class Call:
        def get(self, timeout: float | None = None) -> Any:
            return {"centres": total // 3}

        def cancel(self) -> None:
            raise AssertionError("not cancelled after a good run")

    class Function:
        def spawn(self, **kw: Any) -> Call:
            spawned.append(kw)
            # what the Modal function puts at the signed URL
            out = root / "artifacts/o/m/a/analysis/ball_cands.npz"
            out.parent.mkdir(parents=True, exist_ok=True)
            cands = {f: [(100.0, 50.0, 0.9)] for f in range(0, total, 3)}
            save_ball_cands(
                out,
                cands,
                model=kw["model"],
                every=kw["every"],
                width=kw["width"],
                frames=total,
                fps=fps,
            )
            return Call()

    s3 = FakeS3(root)
    redis = fakeredis.FakeRedis()
    monkeypatch.setattr(analysis, "s3_client", lambda *a: s3)
    monkeypatch.setattr(analysis, "load_detector", lambda settings: Oracle())
    monkeypatch.setattr(ballremote, "modal_function", lambda settings: Function())
    monkeypatch.setattr(ballremote, "budget_redis", lambda settings: redis)
    rep, _ = reporter()
    res = analysis.run_analysis(
        "j",
        "o",
        "m",
        "a",
        "videos",
        "o/m/a/proxy.mp4",
        "o/m/a/",
        KITS,
        settings=JobSettings(
            work_dir=str(tmp_path / "w"), ball_backend="modal", modal_budget_usd=budget
        ),
        reporter=rep,
    )
    obs = np.load(root / "artifacts/o/m/a/analysis/observations.npz")
    if budget:
        assert len(spawned) == 1 and spawned[0]["video_url"].endswith("proxy.mp4?get_object")
        assert res["stats"]["ball_model_status"] == "modal"
        assert res["versions"]["ball"] == "modal:ball_hrp1_fp16_u8-8efd55d05333"
        assert len(obs["ball_frames"]) == len(range(0, total, 3))
        assert b"j" in redis.hgetall(ballremote.BUDGET_KEY)
    else:
        assert spawned == []
        assert res["stats"]["ball_model_status"] == "modal_budget:off"
        assert res["versions"]["ball"] == "yolox"
        assert len(obs["ball_frames"]) == 0
