from __future__ import annotations

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class JobSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HB_", extra="ignore")

    redis_url: str = "redis://localhost:6379/0"
    api_internal_url: str = "http://localhost:8000"
    internal_token: str = "dev-only-internal-token"  # noqa: S105 (local default, overridden in deployments)
    s3_endpoint_url: str | None = "http://localhost:9000"
    s3_region: str = "eu-central-2"
    s3_access_key: str = "handball"
    s3_secret_key: str = "handball-secret"  # noqa: S105
    s3_bucket_artifacts: str = "artifacts"
    work_dir: str = "/tmp/handball-work"  # noqa: S108
    # learned person detector (ADR 025): ONNX weights baked into the GPU worker image; without
    # the file the classical background detector runs (ADR 012)
    detector_model: str = "/models/yolox_s.onnx"
    detect_every: int = 3
    # the camera motion in a quick pass of its own before the observation pass: the hall image
    # reaches the coach after a few percent of the run, to mark the court while it goes on
    motion_first: bool = True
    # 3-frame ball net(s) (docs/plans/produkt-analyse-integration.md step 2): comma-separated,
    # each a local ONNX file (ml/ball/export_onnx.py) or a key in the artifacts bucket (e.g.
    # models/ball/ball_hrp1-<sha12>.onnx), fetched once into ball_cache_dir. Two entries =
    # ensemble (hr1 + hrp1, the default for quality), one = single net (cost comparison).
    # ball_model_sha256: the files' SHA-256 in the same order (required for bucket keys).
    # Empty, missing or a wrong checksum: the YOLOX "sports ball" path stays. TEST PHASE: the
    # nets hr1/hrp1 contain DeepSport data (non-commercial) and must be replaced before go-live.
    ball_model: str = ""
    ball_model_sha256: str = ""
    # the ball nets and ReID only with a GPU (CUDA): on a CPU worker the nets take about 1 to 2 s
    # per frame (a whole game: days), ReID about 2.5 CPU s per video second. ball_allow_cpu=1 lets
    # the ball nets (not ReID) run on a CPU for videos of at most ball_max_minutes (short trials).
    ball_allow_cpu: bool = False
    ball_max_minutes: float = 12.0  # the 10-minute test clips run 10:02 and 10:09
    # longest video the analysis takes in this environment, minutes (0: no limit); longer ones end
    # at once as failed «too long» (the coach is told to cut it), e.g. 15 on the GPU test phase
    analysis_max_minutes: float = 0.0
    ball_cache_dir: str = "/tmp/handball-models"  # noqa: S108
    ball_every: int = 1  # every 2nd frame costs about 6 points on gold v1 (11 on fast balls)
    # input width of the ball nets (frames are scaled to it): 960 halves the CPU time; on gold v1
    # hrp1 at 960 on every 3rd frame 63.5 % against 65.3 % at 1280
    ball_width: int = 1280
    ball_batch: int = 8
    # where the ball net runs when this worker has no GPU (docs/plans/modal-gpu.md): "none" = as
    # before (YOLOX ball path, or the local net on short videos with ball_allow_cpu); "modal" = the
    # net alone on a Modal T4 (app modal_app, function modal_function) while this worker does the
    # rest; it reads the proxy over a presigned URL and puts ball_cands.npz next to the analysis.
    # Needs MODAL_TOKEN_ID / MODAL_TOKEN_SECRET; any failure falls back to "none".
    ball_backend: Literal["none", "modal"] = "none"
    modal_app: str = "handball-ball"
    modal_function: str = "ball_cands"
    modal_environment: str = ""  # Modal environment of the app ("" = the token's default)
    # the net in the Modal image: the stem of its bucket file (name and SHA-256 prefix), checked on
    # return
    modal_ball_model: str = "ball_hrp1_fp16_u8-8efd55d05333"
    modal_ball_width: int = 1280
    modal_ball_every: int = 3
    # hard cap of all Modal ball runs together, USD; each run reserves its worst case (the
    # function timeout at modal_usd_per_hour) before it starts and books its real seconds after.
    # Rate: T4 + 2 cores + 8 GiB = 0.75 USD/h at list price, times 1.75 for a narrow region (the
    # largest surcharge) until the first invoice shows the real one.
    modal_budget_usd: float = 20.0
    modal_usd_per_hour: float = 1.31
    detector_threads: int = 0
    # shirt numbers (PP-OCRv4 text models) and re-identification (person appearance network);
    # each step runs only when its model files are installed
    number_det_model: str = "/models/ch_PP-OCRv4_det_infer.onnx"
    number_rec_model: str = "/models/ch_PP-OCRv4_rec_infer.onnx"
    # frames: every detection frame, as on the GPU image. Until 2026-11-26 every 6th on the CPU;
    # since re-identification is off (half the CPU time) the room goes to the numbers: dev
    # clips Horgen H1/H2: 4 -> 7 and 8 -> 15 tracks with a number
    # (docs/plans/produkt-analyse-integration.md, Rückennummern-Ausbeute)
    number_every: int = 3
    # read a torso only when it is worth it (numbers.NumberGate): new boxes, unsettled numbers,
    # back-off after failed reads; off = every eligible torso on every number frame (as before)
    number_gate: bool = True
    # at most this many CPU seconds of shirt numbers per video second (0: no limit): keeps a whole
    # game under the job timeout on a CPU worker; on the 4-core profile reading every torso cost
    # 1.4 to 2.8 s per video second, the gate about 0.5
    # 1.5 since 2026-11-26 (0.75 before): reading every detection frame took 1.63 s per video
    # second on 4 shared cores (Horgen H1), 0.75 skipped 703 of the number frames
    number_budget: float = 1.5
    # local file or artifacts-bucket key (fetched like the ball nets, with its checksum); test
    # phase: the FastReID weights are trained on MSMT17 (non-commercial), see ml/models
    reid_model: str = "/models/reid.onnx"
    reid_model_sha256: str = ""
    reid_every: int = 30  # frames: about once per second per player
    role_model: str = "/models/roles.onnx"  # player / goalkeeper / referee (ml/roles)
    role_model_sha256: str = ""
    role_every: int = 30
    hallboard_every_s: float = 1.0  # hall scoreboard reading when the video has no overlay
    hallboard_full_every_s: float = 4.0  # whole-frame search for the board while it is not in view
    hallboard_probe_every_s: float = 0.25  # template probes for a locked board out of view
