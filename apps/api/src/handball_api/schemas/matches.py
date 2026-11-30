from __future__ import annotations

import math
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import Field, HttpUrl, model_validator

from handball_api.core.colors import FALLBACK_CLUB_COLOUR
from handball_api.models.enums import JobStatus, MatchFormatKey, MatchStatus, VideoRole, VideoStatus
from handball_api.schemas.common import ApiModel, HexColor, Name


class OpponentCreate(ApiModel):
    name: Name
    primary_color: HexColor | None = None
    secondary_color: HexColor | None = None
    notes: str | None = Field(default=None, max_length=5000)


class OpponentUpdate(ApiModel):
    name: Name | None = None
    primary_color: HexColor | None = None
    secondary_color: HexColor | None = None
    notes: str | None = Field(default=None, max_length=5000)


class OpponentOut(ApiModel):
    id: uuid.UUID
    name: str
    primary_color: str | None
    secondary_color: str | None
    notes: str | None


class OpponentPlayerIn(ApiModel):
    """Number only by default. A name needs a public source (e.g. the league website), addendum
    01 4.9; names are never shown publicly or in highlights."""

    number: int = Field(ge=1, le=99)
    name: Name | None = None
    source: str | None = Field(default=None, max_length=300)
    position: str | None = Field(default=None, pattern=r"^(GK|LW|LB|CB|RB|RW|PV)$")

    @model_validator(mode="after")
    def _source(self) -> OpponentPlayerIn:
        if self.name and not (self.source and self.source.strip()):
            raise ValueError("a name needs the public source it comes from")
        return self


class OpponentPlayerOut(ApiModel):
    id: uuid.UUID
    number: int
    name: str | None
    source: str | None
    position: str | None


class MatchCreate(ApiModel):
    kind: Literal["match", "training", "scouting"] = Field(
        default="match",
        description="training: training video without opponent (4.8); scouting: a video of the "
        "opponent playing another team (the own team does not play, K3)",
    )
    scouting_other: Name | None = Field(
        default=None,
        description="scouting: the team the opponent plays against; it takes the own side in the "
        "analysis (kit_own is its shirt colour)",
    )
    season_id: uuid.UUID | None = None
    opponent_id: uuid.UUID | None = None
    opponent_name: Name | None = None
    kickoff_at: datetime
    is_home: bool = True
    competition: Name | None = None
    venue: Name | None = None
    # the club's colour unless sent (services/matches.py); a scouting match: the fallback
    kit_own: HexColor = FALLBACK_CLUB_COLOUR
    kit_own_gk: HexColor = "#f59e0b"
    kit_opponent: HexColor = "#dc2626"
    kit_opponent_gk: HexColor = "#16a34a"
    kit_referee: HexColor | None = Field(
        default=None,
        description="referee shirt colour when known; left out of the analysis when it is close "
        "to a team's kit",
    )
    opponent_kit: HexColor | None = Field(
        default=None,
        description="the opponent's shirt colour when somebody knows it; also taken from "
        "kit_opponent when that is sent. Remembered for the opponent; never guessed",
    )
    format: MatchFormatKey | None = Field(
        default=None, description="template; default adult_2x30, youth teams youth_2x25"
    )
    player_numbers: bool = Field(
        default=False,
        description="read the shirt numbers (who is who) when the analysis runs on a CPU: about "
        "twice the analysis time; a GPU analysis always reads them (PublicConfig."
        "player_numbers_option)",
    )
    period_s: int | None = Field(default=None, ge=60, le=3600)
    periods: int | None = Field(default=None, ge=1, le=4)
    is_demo: bool = Field(
        default=False, description="marks demo or synthetic data, shown as Demo in the UI"
    )

    @model_validator(mode="after")
    def _opponent(self) -> MatchCreate:
        if (self.kind == "scouting") != bool(self.scouting_other):
            raise ValueError("scouting_other: the other team of a scouting match, only there")
        if self.kind == "training":
            if self.opponent_id or self.opponent_name:
                raise ValueError("a training has no opponent")
        elif (self.opponent_id is None) == (self.opponent_name is None):
            raise ValueError("give either opponent_id or opponent_name")
        if self.kickoff_at.tzinfo is None:
            raise ValueError("kickoff_at needs a timezone")
        return self


class MatchUpdate(ApiModel):
    kickoff_at: datetime | None = None
    scouting_other: Name | None = Field(
        default=None, description="scouting matches only: the other team's name"
    )
    is_home: bool | None = None
    competition: Name | None = None
    venue: Name | None = None
    kit_own: HexColor | None = None
    kit_own_gk: HexColor | None = None
    kit_opponent: HexColor | None = None
    kit_opponent_gk: HexColor | None = None
    kit_referee: HexColor | None = Field(default=None, description="null clears it (unknown)")
    opponent_kit: HexColor | None = Field(
        default=None, description="the opponent's shirt colour; null clears it (unknown)"
    )
    player_numbers: bool | None = Field(
        default=None, description="see MatchCreate; for the next analysis, null: unchanged"
    )
    format: MatchFormatKey | None = None
    period_s: int | None = Field(default=None, ge=60, le=3600)
    periods: int | None = Field(default=None, ge=1, le=4)
    score_own: int | None = Field(default=None, ge=0, le=99)
    score_opponent: int | None = Field(default=None, ge=0, le=99)
    halftime_own: int | None = Field(default=None, ge=0, le=99)
    halftime_opponent: int | None = Field(default=None, ge=0, le=99)


class SyncOut(ApiModel):
    """Camera sync against the main video. `applied` is false when the audio match was too weak."""

    offset_ms: int | None = None
    confidence: float | None = None
    source: Literal["audio", "user_correction"] | None = None
    applied: bool | None = None


class VideoOut(ApiModel):
    id: uuid.UUID
    role: VideoRole
    status: VideoStatus
    filename: str
    size_bytes: int
    duration_s: float | None
    fps: float | None
    width: int | None
    height: int | None
    codec: str | None
    has_hls: bool
    has_poster: bool
    has_thumbnails: bool
    time_offset_ms: int
    sync: SyncOut | None
    quality_report: dict[str, Any] | None
    error: str | None
    created_at: datetime
    # a part of the match timeline (two halves, a recording the phone split): its number from 1
    # and where it starts on the match timeline; None for other files and while not placed
    part: int | None = None
    part_start_ms: int | None = None
    # the half this part is when the match is two halves with a side change between them; None:
    # the parts are named «Teil 1 / Teil 2» (a split recording, more parts, a short one)
    half: int | None = None
    # the same file is already in the match (checksum): this copy is not used
    duplicate_of: uuid.UUID | None = None


class JobOut(ApiModel):
    id: uuid.UUID
    kind: str
    status: JobStatus
    progress: float
    stages: dict[str, Any]
    error: str | None
    video_asset_id: uuid.UUID | None
    started_at: datetime | None
    finished_at: datetime | None
    # answer to a worker report: court points the coach marked on the hall image while this
    # analysis ran, `{points, space, frame_ms}` (the worker uses them at its court stage)
    court_points: dict[str, Any] | None = None


ProgressStage = Literal["upload", "ingest", "analysis", "done"]
ProgressState = Literal["running", "queued", "waiting", "stalled", "interrupted", "done", "failed"]


class FileProgressOut(ApiModel):
    """Where one file of a match is (services/progress): its step in the coach's words, how far
    the step is, how long it probably takes, and whether it moves."""

    video_id: uuid.UUID
    filename: str
    role: VideoRole
    part: int | None = Field(default=None, description="its number on the match timeline, from 1")
    half: int | None = Field(default=None, description="1 or 2 when the parts are two halves")
    stage: ProgressStage = Field(
        description="upload: hochladen; ingest: einlesen (converting for playback and analysis); "
        "analysis: analysieren; done: fertig"
    )
    state: ProgressState = Field(
        description="running; queued: waits for a free worker; waiting: waits for the analysis of "
        "an earlier part; stalled: no report from the worker for a while; interrupted: the upload "
        "stopped (closed tab, lost connection); done; failed"
    )
    step: str | None = Field(
        default=None, description="the technical sub-step (download, transcode, observe, ...)"
    )
    fraction: float | None = Field(
        default=None, ge=0, le=1, description="how far the current stage is; null while unknown"
    )
    overall: float = Field(ge=0, le=1, description="the whole way of this file, all stages")
    stage_started_at: datetime | None = None
    last_activity_at: datetime | None = Field(
        default=None, description="the last sign of life: a part uploaded, a worker report"
    )
    eta_s: int | None = Field(
        default=None, description="seconds left in the current stage; null: cannot be estimated"
    )
    finish_s: int | None = Field(
        default=None,
        description="seconds until the file is done with all its stages; null while unknown",
    )
    eta_basis: Literal["measured", "history"] | None = Field(
        default=None,
        description="measured: from the pace of this run; history: from video length and the "
        "pace of the latest runs",
    )
    eta_range_s: list[int] | None = Field(
        default=None,
        description="[low, high] seconds left, measured from the pace of the running step (since "
        "it began and over the last minutes); null when not measured",
    )
    uploaded_bytes: int | None = None
    size_bytes: int | None = None
    duration_s: float | None = None
    uploaded_by_id: uuid.UUID | None = Field(
        default=None,
        description="who uploaded the file (told when the analysis is done); null for files "
        "from before and once the account is gone",
    )
    idle_s: int | None = Field(
        default=None, description="seconds without a sign of life (stalled, interrupted, queued)"
    )
    restart_at: datetime | None = Field(
        default=None, description="stalled: when the watchdog restarts the step at the latest"
    )
    restarted: bool = Field(
        default=False, description="this step was restarted once already after it went silent"
    )
    error: str | None = Field(default=None, description="failed: a stable failure code")
    court: Literal["mark", "taken"] | None = Field(
        default=None,
        description="analysis running: 'mark' once its hall image is there and before its court "
        "stage (the court marked now is taken by this run, no second run); 'taken' when the "
        "coach marked it for this run already",
    )
    retry: bool = Field(
        default=True,
        description="failed: whether starting the step again can help (not after a timeout on "
        "the same file, an unreadable or too short file, an abandoned upload)",
    )
    limit_s: int | None = Field(
        default=None, description="failed with timeout: how long the step may compute"
    )


class MatchProgressOut(ApiModel):
    """Uploads and processing of one match, for the progress in the head, on Spiele and in the
    match (K6, K13, B4). Present while something runs and a while after it ended."""

    match_id: uuid.UUID
    team_id: uuid.UUID
    kind: str
    opponent_name: str
    scouting_other: str | None = None
    kickoff_at: datetime
    is_home: bool
    stage: ProgressStage = Field(description="the step of the file furthest behind")
    state: ProgressState
    overall: float = Field(ge=0, le=1)
    eta_s: int | None = Field(
        default=None, description="seconds until everything is done; null: cannot be estimated"
    )
    eta_range_s: list[int] | None = Field(
        default=None,
        description="[low, high] seconds until everything is done, when each file's time is "
        "measured; null otherwise",
    )
    finished_at: datetime | None = Field(
        default=None, description="done or failed: when the last step ended"
    )
    files: list[FileProgressOut]


class OpponentColors(ApiModel):
    """The opponent's colours for this match (docs/design/ux-reset). The web applies the clash rule
    (lib/color.ts, opponentShown); nothing here is guessed."""

    color: str | None = Field(description="first colour; null while nobody said it")
    second: str | None = Field(description="second colour, for the clash rule")
    source: Literal["match", "opponent"] | None = Field(
        description="match: said for this match; opponent: remembered from an earlier match"
    )


class MatchOut(ApiModel):
    id: uuid.UUID
    team_id: uuid.UUID
    season_id: uuid.UUID
    kind: str
    opponent: OpponentOut | None = Field(description="null for trainings")
    kickoff_at: datetime
    is_home: bool
    competition: str | None
    venue: str | None
    kit_own: str
    kit_own_gk: str
    kit_opponent: str
    kit_opponent_gk: str
    kit_referee: str | None = Field(default=None, description="null: unknown")
    kit_warnings: list[str] = Field(description="kit pairs with similar colours, e.g. own/opponent")
    player_numbers: bool = Field(
        default=False, description="shirt numbers asked for on a CPU analysis (see MatchCreate)"
    )
    opponent_colors: OpponentColors | None = Field(default=None, description="null for trainings")
    format: str
    period_s: int
    periods: int
    score_own: int | None
    score_opponent: int | None
    halftime_own: int | None
    halftime_opponent: int | None
    status: MatchStatus
    source: str
    is_demo: bool
    kickoff_ms: dict[str, int] | None
    report_extra: dict[str, Any] | None
    videos: list[VideoOut]
    jobs: list[JobOut]
    scouting_other: str | None = Field(
        default=None, description="scouting: the team the opponent plays against"
    )
    official_game: bool = Field(
        default=False,
        description="a game of the federation's schedule (handball.ch): its official report comes "
        "by itself; false for a match the source does not know (app review TXT-06)",
    )
    progress: MatchProgressOut | None = Field(
        default=None,
        description="uploads and processing while they run and a while after (services/progress); "
        "only in the single match read",
    )


class MatchSummary(ApiModel):
    id: uuid.UUID
    team_id: uuid.UUID
    kind: str
    opponent_name: str = Field(description="empty for trainings")
    kickoff_at: datetime
    is_home: bool
    competition: str | None
    score_own: int | None
    score_opponent: int | None
    status: MatchStatus
    is_demo: bool
    has_video: bool
    opponent_color: str | None = Field(
        default=None, description="the opponent's colour for the kit chip; null while unknown"
    )
    has_report: bool = Field(
        default=False, description="events from a match report (handball.ch or paper) exist"
    )
    scouting_other: str | None = Field(
        default=None, description="scouting: the team the opponent plays against"
    )


class UploadCreate(ApiModel):
    role: VideoRole = VideoRole.MAIN
    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(gt=0)
    content_type: str = Field(default="video/mp4", max_length=100, pattern=r"^video/[\w.+-]+$")


class UploadOut(ApiModel):
    video: VideoOut
    part_size: int
    part_count: int
    resumed: bool = Field(
        default=False,
        description="the unfinished upload of the same file: list its parts and send the rest",
    )


class PartsRequest(ApiModel):
    numbers: list[int] = Field(min_length=1, max_length=100)


class PartUrl(ApiModel):
    number: int
    url: str


class UploadedPartOut(ApiModel):
    number: int
    etag: str
    size: int


class CompletePart(ApiModel):
    number: int = Field(ge=1, le=10000)
    etag: str = Field(min_length=1, max_length=100)


class UploadComplete(ApiModel):
    parts: list[CompletePart] = Field(min_length=1, max_length=10000)


class LinkImport(ApiModel):
    url: HttpUrl
    role: VideoRole = VideoRole.MAIN


class VideoUpdate(ApiModel):
    time_offset_ms: int = Field(ge=-3_600_000, le=3_600_000)


# ---- clips, playlists, comments, annotations ------------------------------------------------


class ClipCreate(ApiModel):
    match_id: uuid.UUID
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    title: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _window(self) -> ClipCreate:
        if self.end_ms <= self.start_ms:
            raise ValueError("end_ms must be after start_ms")
        if self.end_ms - self.start_ms > 10 * 60 * 1000:
            raise ValueError("a clip is at most 10 minutes long")
        return self


class ClipOut(ApiModel):
    id: uuid.UUID
    match_id: uuid.UUID
    start_ms: int
    end_ms: int
    title: str | None
    source: str


class PlaylistCreate(ApiModel):
    title: Name
    description: str | None = Field(default=None, max_length=2000)
    shared_with_players: bool = False


class PlaylistUpdate(ApiModel):
    title: Name | None = None
    description: str | None = Field(default=None, max_length=2000)
    shared_with_players: bool | None = None


class PlaylistItemCreate(ApiModel):
    clip_id: uuid.UUID | None = None
    clip: ClipCreate | None = None
    note: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _one(self) -> PlaylistItemCreate:
        if (self.clip_id is None) == (self.clip is None):
            raise ValueError("give either clip_id or clip")
        return self


class PlaylistItemOut(ApiModel):
    id: uuid.UUID
    position: int
    note: str | None
    clip: ClipOut
    match_label: str
    video_id: uuid.UUID | None = Field(description="ready main video of the clip's match")


class PlaylistOut(ApiModel):
    id: uuid.UUID
    team_id: uuid.UUID
    title: str
    description: str | None
    shared_with_players: bool
    item_count: int
    created_at: datetime


class PlaylistDetail(PlaylistOut):
    items: list[PlaylistItemOut]


class ReorderIn(ApiModel):
    item_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


class CommentCreate(ApiModel):
    t_ms: int = Field(ge=0)
    body: str = Field(min_length=1, max_length=2000)


class CommentOut(ApiModel):
    id: uuid.UUID
    t_ms: int
    body: str
    author_id: uuid.UUID | None
    author_name: str | None
    created_at: datetime
    can_delete: bool


Point = tuple[float, float]


class Shape(ApiModel):
    kind: Literal["arrow", "line", "circle", "freehand", "spotlight", "text"]
    points: list[tuple[float, float]] = Field(min_length=1, max_length=500)
    color: HexColor = "#facc15"
    width: float = Field(default=3, ge=1, le=20)
    text: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _normalised(self) -> Shape:
        if any(not (0 <= x <= 1 and 0 <= y <= 1) for x, y in self.points):
            raise ValueError("points are normalised to [0, 1]")
        return self


class AnnotationCreate(ApiModel):
    t_ms: int = Field(ge=0)
    duration_ms: int = Field(default=3000, ge=200, le=60_000)
    shapes: list[Shape] = Field(min_length=1, max_length=50)


class AnnotationOut(ApiModel):
    id: uuid.UUID
    t_ms: int
    duration_ms: int
    shapes: list[Shape]
    author_id: uuid.UUID | None
    created_at: datetime


# ---- internal (worker callbacks) ------------------------------------------------------------


class JobUpdate(ApiModel):
    status: JobStatus
    progress: float = Field(ge=0, le=1)
    stage: str | None = None
    stages: dict[str, Any] | None = None
    error: str | None = Field(default=None, max_length=4000)
    result: dict[str, Any] | None = None
    # analysis, while it runs: the hall image is stored, `{camera, panorama: {width, height}}`
    view: dict[str, Any] | None = None
    gpu_seconds: float | None = None
    cost_chf: float | None = None


# ---- analysis (pipeline stages 2 to 5) ------------------------------------------------------


class CalibrationOut(ApiModel):
    homography: list[list[float]]
    image_size: list[int]
    confidence: float
    reprojection_px: float
    source: str
    created_at: datetime


class TrackOut(ApiModel):
    track_no: int
    team: str | None
    team_confidence: float | None
    first_ms: int
    last_ms: int
    observed_share: float
    player_id: uuid.UUID | None
    player_confidence: float | None
    number: int | None
    identity_source: str | None
    physical: dict[str, Any] | None
    source: str


class TrackIdentity(ApiModel):
    """Manual identity for a track; both null clears it."""

    player_id: uuid.UUID | None = None
    number: int | None = Field(default=None, ge=0, le=99)


class FormationSegment(ApiModel):
    team: Literal["home", "away"]
    formation: str
    start_ms: int
    end_ms: int
    confidence: float


class HallOut(ApiModel):
    name: str | None = Field(description="the match's hall (venue), or a suggestion")
    source: Literal["official", "match", "home_matches"] | None = Field(
        default=None,
        description="official game data, the match as entered, or the team's usual home hall "
        "(a home game without a venue)",
    )
    calibrated_videos: int = Field(
        default=0,
        description="earlier videos of this hall with a court a person clicked or confirmed: "
        "the analysis carries their court over when the camera stood at the same place",
    )


class AnalysisOut(ApiModel):
    status: Literal["none", "running", "ready", "failed"]
    formations: list[FormationSegment] = Field(default_factory=list)
    auto_events: dict[str, Any] | None = Field(
        default=None, description="automatic events: counts, sides, boundaries, what is missing"
    )
    calibration: CalibrationOut | None
    tracks: list[TrackOut]
    chunk_ms: int | None
    chunks: int | None
    view_chunks: int | None = Field(
        default=None,
        description="moving camera: files of where the camera looked (GET .../views/{n}, "
        "hall image -> frame per frame), so overlays follow the picture; none for a fixed "
        "camera or an analysis from before",
    )
    frame_size: list[int] | None = Field(
        default=None, description="width and height of the frame the view files map into"
    )
    fps: float | None
    detector: str | None
    elapsed_s: float | None
    error: str | None
    camera: Literal["fixed", "moving"] | None = None
    panorama: PanoramaOut | None = None  # hall image to mark the court on
    needs_calibration: bool = False  # the court was not found automatically
    calibration_error: str | None = None
    calibration_info: dict[str, Any] | None = Field(
        default=None,
        description="automatic calibration: goal fit, players on the court, camera position; "
        "method 'hall' when the court was carried over from an earlier video of the hall "
        "(reference_video_id; sure when the hall images matched well enough not to ask); "
        "hall_tried lists earlier videos that did not fit",
    )
    hall: HallOut | None = None
    calibration_state: Literal[
        "confirmed", "suggested", "missing", "updating", "undeterminable"
    ] = Field(
        default="missing",
        description="confirmed: set or confirmed by a person (or carried over from such a court "
        "with a sure hall match); suggested: the automatic court, a proposal to confirm or to "
        "click anew (calibration_suggestion); missing: no court; updating: a clicked court is "
        "being applied; undeterminable: the coach said it cannot be set on this video",
    )
    calibration_suggestion: CalibrationSuggestionOut | None = None
    calibration_origin: CalibrationOriginOut | None = Field(
        default=None,
        description="where a confirmed court came from when nobody set it on this video: "
        "carried over from an earlier video of the same hall; null for a court a person clicked "
        "or confirmed on this video, an automatic court and no court",
    )
    court_clicks: CourtClicksIn | None = Field(
        default=None, description="the coach's latest line clicks, to edit them again"
    )
    error_code: str | None = Field(
        default=None,
        description="calibration, unreadable, too_short, too_long, timeout, stalled or generic",
    )


class CalibrationPoint(ApiModel):
    image: tuple[float, float]
    court: tuple[float, float]
    height_m: float = Field(
        default=0.0, ge=0.0, le=2.5, description="above the floor, e.g. 2 for the crossbar"
    )

    @model_validator(mode="after")
    def _ranges(self) -> CalibrationPoint:
        x, y = self.court
        if not (-5 <= x <= 45 and -5 <= y <= 25):
            raise ValueError("court point outside the court area")
        # a corner may lie outside the picture: with a panning camera the near corners are
        # often out of view (real-video test E03); only absurd values are refused
        if not all(math.isfinite(v) and abs(v) <= 20_000 for v in self.image):
            raise ValueError("image point too far outside the frame")
        return self


class CalibrationIn(ApiModel):
    points: list[CalibrationPoint] = Field(min_length=4, max_length=40)
    # "frame": image points in the video frame at frame_ms; "panorama": on the hall image
    space: Literal["frame", "panorama"] = "frame"
    frame_ms: int = Field(default=0, ge=0)


Pixel = tuple[float, float]


def _finite_px(p: Pixel) -> Pixel:
    if not all(math.isfinite(v) and abs(v) <= 20_000 for v in p):
        raise ValueError("image point too far outside the image")
    return p


class CourtClicksIn(ApiModel):
    """Clicks on court lines and named court points (handball_court.clicks: LINES, KEYPOINTS)."""

    # "panorama": on the hall image of the last analysis; "frame": the video frame at frame_ms
    space: Literal["frame", "panorama"] = "panorama"
    frame_ms: int = Field(default=0, ge=0)
    lines: dict[str, list[Pixel]] = Field(
        default_factory=dict,
        max_length=12,
        description="line name (side_near, side_far, goal_left, goal_right, centre, six_left, "
        "six_right, nine_left, nine_right) -> two or more clicks on it",
    )
    points: dict[str, Pixel] = Field(
        default_factory=dict, max_length=40, description="named court point -> its click"
    )

    @model_validator(mode="after")
    def _sizes(self) -> CourtClicksIn:
        for clicks in self.lines.values():
            if len(clicks) > 12:
                raise ValueError("at most 12 clicks per line")
            for p in clicks:
                _finite_px(p)
        for p in self.points.values():
            _finite_px(p)
        return self


class CalibrationSuggestionOut(ApiModel):
    """The court proposed while calibration_state is "suggested"; confirming it is
    POST .../calibration/confirm."""

    source: Literal["hall", "auto"] = Field(
        description="hall: carried over from an earlier video of the same hall; auto: found "
        "automatically"
    )
    homography: list[list[float]] = Field(description="court metres -> image px (3x3)")
    image_size: tuple[int, int]
    space: Literal["panorama"] = "panorama"
    from_video_id: uuid.UUID | None = None
    from_kickoff_at: datetime | None = Field(
        default=None, description="kickoff of the match of from_video_id, for the label"
    )


class CalibrationOriginOut(ApiModel):
    """A confirmed court carried over from an earlier video of the same hall (calibration_state
    "confirmed"), for the note that says so and offers to click the court anew."""

    source: Literal["hall"] = "hall"
    hall: str | None = Field(default=None, description="the hall's name, when known")
    reference_video_id: uuid.UUID | None = Field(
        default=None, description="the earlier video whose court was carried over"
    )
    reference_match_id: uuid.UUID | None = Field(
        default=None, description="the match of reference_video_id"
    )
    reference_kickoff_at: datetime | None = Field(
        default=None, description="kickoff of that match, for the label"
    )


class CourtUndeterminableIn(ApiModel):
    reason: Literal["too_far", "cut", "other"] | None = None


class PerClickOut(ApiModel):
    lines: dict[str, list[float | None]] = Field(
        description="px per click, as the request listed them; null for a dropped click"
    )
    points: dict[str, float]


class ClickResidualOut(ApiModel):
    median: float
    max: float


class DroppedClickOut(ApiModel):
    kind: Literal["point", "line"]
    name: str
    index: int | None = Field(description="the click's index on its line; null for a point")


class CourtClicksOut(ApiModel):
    homography: list[list[float]] = Field(description="court metres -> image px (3x3)")
    image_size: tuple[int, int]
    residual_px: ClickResidualOut = Field(description="distance of the clicks to the court")
    dropped: list[DroppedClickOut] = Field(
        default_factory=list, description="clicks left out as off the line (a neighbouring line)"
    )
    per_click_px: PerClickOut


class CourtClicksJobOut(CourtClicksOut):
    job_id: uuid.UUID


class CourtLineOut(ApiModel):
    kind: Literal["line", "arc"]
    court: list[tuple[float, float]] = Field(description="polyline in court metres")


class CourtModelOut(ApiModel):
    """The clickable court: x 0..40 m from the left goal line, y 0..20 m from the bottom side."""

    lines: dict[str, CourtLineOut]
    points: dict[str, tuple[float, float]]


class PanoramaOut(ApiModel):
    width: int
    height: int


# ---- the Anlauf graphics (docs/design/ux-reset/ANLAUF.md, section 10) -------------------------

GraphicsSource = Literal["analysis", "demo"]


class ReportGoalOut(ApiModel):
    minute: float | None
    team: Literal["own", "opp"]


class GoalRunOut(ApiModel):
    event_id: uuid.UUID
    team: Literal["own", "opp"]
    minute: float | None
    number: int | None
    player_id: uuid.UUID | None = None
    zone: str | None = Field(description="la, ra, rl, rm, rr, kr, m7 or gs")
    zone_source: Literal["coach", "estimated", "unknown"] | None = Field(
        default=None,
        description="who gave the zone: the coach, an estimate from the tracks, the coach did "
        "not know (unknown); null: nobody yet",
    )
    scene: tuple[int, int] | None = Field(
        default=None,
        description="the goal's scene on the match timeline (ms): 8 s before to 2 s after, a "
        "goal from a goal candidate 12 s before to 2 s after",
    )
    spot_by_coach: bool = Field(
        default=False,
        description="the zone was given by a person (tapped, or the estimate confirmed with one "
        "tap); only these make the three things and count as «mit Wurfort» (an estimate nobody "
        "confirmed does not)",
    )
    spot_missing: bool = Field(
        default=False,
        description="a goal in the video whose shot place nobody gave yet (asked in Prüfen)",
    )
    run: list[tuple[float, float]] = Field(
        description="the scorer's way before the shot, half court (goal at the top, metres); "
        "empty without tracking"
    )
    shot: tuple[float, float] | None = Field(
        description="the shot spot, half court; null for a goal without a known spot"
    )
    aim: tuple[float, float] | None
    confirmed: bool = Field(description="false: the shot spot is estimated")
    by_coach: bool = Field(
        default=False,
        description="the goal itself comes from a person (confirmed in Prüfen, marked by hand), "
        "not from the analysis or a match report",
    )
    source: Literal["tracking", "marked", "demo"] | None
    has_video: bool
    t_ms: int | None = Field(default=None, description="video time of the goal")


class PhaseOut(ApiModel):
    kind: Literal["power_play", "short_handed", "fast_break"]
    count: int
    windows: list[tuple[float, float]] = Field(description="minutes")
    goals_us: int
    goals_them: int
    estimated: bool


class CheckOut(ApiModel):
    id: uuid.UUID
    kind: str
    frame_ref: int = Field(description="video time in ms")
    box: list[float] | None
    seconds_in_view: float | None
    suggested_side: str | None
    candidates: list[dict[str, Any]]
    copy_from: uuid.UUID | None = Field(
        default=None,
        description="court question of a further part: the part whose court can be taken over",
    )


class GraphicsPartOut(ApiModel):
    video_id: uuid.UUID
    start_ms: int = Field(description="where the part starts on the match timeline")
    duration_ms: int | None
    analysis: Literal["none", "running", "ready", "failed"] = "none"


class CheckNoticeOut(ApiModel):
    """Why Prüfen asks little or nothing (second round A6, A7): the analysis found too little,
    or it failed. The web says it in the coach's words with what helps."""

    reason: str = Field(
        description="found little: camera_motion, no_floor, flat_view, few_people, court "
        "(court not recognised), no_play; failed: calibration, unreadable, too_short, too_long, "
        "timeout, stalled, generic"
    )
    failed: bool = Field(default=False, description="the analysis failed")
    video_id: uuid.UUID
    duration_s: float | None = Field(default=None, description="length of that video")
    limit_s: int | None = Field(
        default=None, description="timeout: how long the analysis of this video may compute"
    )


class GraphicsFileOut(ApiModel):
    video_id: uuid.UUID
    filename: str
    state: Literal["none", "uploading", "running", "ready", "failed"]


class MatchGraphicsOut(ApiModel):
    has_video: bool
    analysis: Literal["none", "running", "ready", "failed"] = Field(
        default="none", description="the latest analysis of the timeline video"
    )
    analysis_at: datetime | None = Field(
        default=None, description="when the latest analysis finished; null unless ready"
    )
    has_report: bool = Field(default=False, description="goals from a match report exist")
    span: tuple[float, float] | None = Field(
        default=None, description="match minutes the video covers; null without throw-off"
    )
    field_confirmed: bool | None = Field(description="null without a video")
    report_goals: list[ReportGoalOut]
    goals: list[GoalRunOut]
    phases: list[PhaseOut]
    checks: list[CheckOut] = Field(
        description="the questions of Prüfen, in order: what three things need (the one count)"
    )
    more_checks: list[CheckOut] = Field(
        default_factory=list,
        description="beyond the budget of the main round: further goal moments, questions left "
        "with «Weiss nicht», what a file that found little proposed; offered, never counted",
    )
    notice: CheckNoticeOut | None = Field(
        default=None, description="why there is little or nothing to ask"
    )
    goals_missing: int | None = Field(
        default=None,
        description="goals of the final score without a place in the video yet; null without "
        "a final score",
    )
    skipped: int = Field(default=0, description="questions left with «Weiss nicht» this round")
    files: list[GraphicsFileOut] = Field(
        default_factory=list, description="every file of the match that is a part of it"
    )
    source: GraphicsSource
    parts: list[GraphicsPartOut] = Field(
        default_factory=list,
        description="the files of the match on its timeline (two halves, a split recording)",
    )


class SceneTrackOut(ApiModel):
    team: Literal["own", "opp", "ref"]
    number: int | None
    xy: list[tuple[float, float]] = Field(description="court metres, the attacked goal at x = 0")
    ts: list[float] | None = Field(
        default=None,
        description="when each point is, as a share of the scene (0 to 1); null for drawn scenes",
    )


class BallStretchOut(ApiModel):
    from_s: float
    to_s: float
    team: Literal["own", "opp"]
    number: int


class ScorerOut(ApiModel):
    team: Literal["own", "opp"]
    number: int


class SceneCameraOut(ApiModel):
    event_id: uuid.UUID
    clock_s: float | None
    video_s: float | None = Field(
        default=None, description="video time at the scene start, for scenes without a clock"
    )
    duration_s: float
    right: bool = Field(
        default=False, description="the attack goes to the goal at x = 40, as the video shows it"
    )
    field_confirmed: bool | None
    tracks: list[SceneTrackOut]
    ball: list[BallStretchOut] = Field(
        description="who held the ball, only where it was found; empty until the analysis "
        "delivers ball and holder"
    )
    scorer: ScorerOut | None
    shot: tuple[float, float] | None
    confirmed: bool
    source: GraphicsSource
