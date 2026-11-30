"""Person detection (BRIEF 7.2 stage 3) behind the `Detector` interface.

- `BackgroundDetector` (source "heuristic"): fixed cameras. A running median background, colour
  distance in Lab, morphology and connected components restricted to the court (+2 m). Blobs that
  are wider than a single player at that image position are split. No training data needed.
- `MovingBackgroundDetector` (source "heuristic"): panning and zooming cameras. The background of
  every frame is rendered from the hall panorama (`motion.CameraMotion`), the court homography of
  the frame follows from the panorama calibration and the camera rotation; detection itself is the
  same as for a fixed camera.
- `YoloxDetector` (source "model"): YOLOX COCO weights (Apache-2.0) via ONNX Runtime; people and
  the ball, filtered to the court with `filter_on_court`.
- `OnnxDetector` (source "model"): runs any exported detector with the common
  [x1, y1, x2, y2, score, class] output, batched, on ONNX Runtime (CUDA EP when available).
  Weights come from the model registry, never from the repository (ADR 003).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np
from numpy.typing import NDArray

from handball_vision import geometry
from handball_vision.calibration import Calibration

U8 = NDArray[Any]  # images (OpenCV returns loosely typed arrays)


@dataclass(frozen=True)
class Detection:
    x1: float
    y1: float
    x2: float
    y2: float
    score: float
    cls: str = "person"

    @property
    def foot(self) -> tuple[float, float]:
        return ((self.x1 + self.x2) / 2, self.y2)

    @property
    def height(self) -> float:
        return self.y2 - self.y1


class Detector(Protocol):
    source: str

    def detect(self, frames: list[U8]) -> list[list[Detection]]: ...


def _clip_front(
    h: NDArray[np.float64], poly: NDArray[np.float64], eps: float = 1e-3
) -> NDArray[np.float64]:
    """Clip a court polygon to the part in front of the camera (homogeneous w > eps).

    w is affine in court coordinates, so this is a half-plane clip (Sutherland-Hodgman). Needed for
    panning cameras, where parts of the court can be behind the current view.
    """
    w = poly @ h[2, :2] + h[2, 2]
    out: list[NDArray[np.float64]] = []
    for k in range(len(poly)):
        a, b, wa, wb = poly[k], poly[(k + 1) % len(poly)], w[k], w[(k + 1) % len(poly)]
        if wa > eps:
            out.append(a)
        if (wa > eps) != (wb > eps):
            out.append(a + (eps - wa) / (wb - wa) * (b - a))
    return np.array(out).reshape(-1, 2)


def court_mask(calib: Calibration, margin_m: float = 2.0) -> U8:
    w, h = calib.image_size
    court = np.array(
        [
            [-margin_m, -margin_m],
            [40 + margin_m, -margin_m],
            [40 + margin_m, 20 + margin_m],
            [-margin_m, 20 + margin_m],
        ]
    )
    mask = np.zeros((h, w), np.uint8)
    front = _clip_front(calib.homography, court)
    if len(front) >= 3:
        poly = np.clip(calib.to_image(front), -1e5, 1e5)
        cv2.fillPoly(mask, [poly.round().astype(np.int32)], 255)
    return mask


def expected_height_grid(
    calib: Calibration, xs: NDArray[np.float64], ys: NDArray[np.float64], player_m: float = 1.85
) -> NDArray[np.float64]:
    """Vectorised `expected_height_px` for image points (xs, ys); 0 where it is undefined."""
    img = np.column_stack([xs.ravel(), ys.ravel()])
    with np.errstate(all="ignore"):
        court = calib.to_court(img)
        half = np.array([0.5, 0.0])
        a = calib.to_image(court - half)
        b = calib.to_image(court + half)
        out = np.linalg.norm(b - a, axis=1) * player_m
    out = np.where(np.isfinite(out), out, 0.0)
    return np.asarray(out.reshape(xs.shape), np.float64)


def expected_height_px(
    calib: Calibration, foot: tuple[float, float], player_m: float = 1.85
) -> float:
    """Approximate player height in pixels at an image position from the ground homography.

    Without the full camera matrix we use the local scale of the court plane: the image length
    of 1 m in depth direction times a factor that relates standing height to ground depth for
    elevated cameras (calibrated on the synthetic camera family, roughly 1.0 to 1.4).
    """
    cx, cy = calib.to_court(np.array([foot]))[0]
    pts = calib.to_image(np.array([[cx - 0.5, cy], [cx + 0.5, cy]]))
    lateral = float(np.linalg.norm(pts[1] - pts[0]))  # pixels per metre across the image
    return lateral * player_m


class BackgroundDetector:
    source = "heuristic"

    def __init__(self, calib: Calibration, threshold: float = 26.0, scale: float = 0.5) -> None:
        self.calib = calib
        self.scale = scale
        w, h = calib.image_size
        self.size = (round(w * scale), round(h * scale))
        self.mask = cv2.resize(court_mask(calib), self.size, interpolation=cv2.INTER_NEAREST)
        self._bg_f: NDArray[np.float32] = np.zeros(0, np.float32)
        self.threshold = threshold
        self.background: U8 | None = None
        # expected player height (px, at detection scale) for every image row band, via the homography
        self._exp = self._expected_height_table()

    def _expected_height_table(self) -> NDArray[np.float64]:
        w, h = self.size
        xs, ys = np.meshgrid(np.arange(0, w, 16, dtype=np.float64), np.arange(h, dtype=np.float64))
        table = np.zeros((h, w // 16 + 1))
        table[:, : xs.shape[1]] = (
            expected_height_grid(self.calib, xs / self.scale, ys / self.scale) * self.scale
        )
        return table

    def exp_h(self, x: float, y: float) -> float:
        h, _ = self._exp.shape
        return float(
            self._exp[int(np.clip(y, 0, h - 1)), int(np.clip(x, 0, self.size[0] - 1)) // 16]
        )

    def _small(self, frame: U8) -> U8:
        return (
            frame if self.scale == 1 else cv2.resize(frame, self.size, interpolation=cv2.INTER_AREA)
        )

    def warm_up(self, frames: list[U8]) -> None:
        """Background from frames sampled across the video (players move, the hall does not)."""
        labs = [cv2.cvtColor(self._small(f), cv2.COLOR_BGR2LAB) for f in frames]
        self.background = np.median(np.stack(labs), axis=0).astype(np.uint8)
        self._bg_f = self.background.astype(np.float32)

    def _update(self, lab: U8, foreground: U8 | None) -> None:
        """Selective, slow update: only where no player is, so standing players never fade in."""
        if self.background is None:
            self.background = lab.copy()
            self._bg_f = lab.astype(np.float32)
            return
        still = foreground == 0 if foreground is not None else np.ones(lab.shape[:2], bool)
        cv2.accumulateWeighted(
            lab.astype(np.float32), self._bg_f, 0.01, mask=still.astype(np.uint8)
        )
        self.background = self._bg_f.astype(np.uint8)

    def _split(self, blob: U8, ox: int, oy: int) -> list[tuple[float, float, float, float, float]]:
        """Greedy decomposition of a foreground blob into player-sized boxes, feet first."""
        boxes = []
        remaining = blob.copy()
        total = int(remaining.sum() // 255)
        for _ in range(6):
            ys, xs = np.nonzero(remaining)
            if len(ys) < max(15, total * 0.12):
                break
            foot_y = int(ys.max())
            cols = xs[ys >= foot_y - 2]
            fx = float(np.median(cols))
            eh = self.exp_h(ox + fx, oy + foot_y)
            if eh <= 0:
                break
            ew = eh * 0.36
            x1, x2 = fx - ew / 2, fx + ew / 2
            y1 = foot_y - eh
            region = remaining[max(0, int(y1)) : foot_y + 1, max(0, int(x1)) : int(x2) + 1]
            fill = float(region.sum() / 255 / max(1.0, ew * eh))
            if fill < 0.18:
                remaining[max(0, foot_y - 2) :, :] = 0  # stray pixels at the bottom
                continue
            boxes.append(
                (ox + x1, oy + max(0.0, y1), ox + x2, float(oy + foot_y + 1), min(1.0, fill * 1.6))
            )
            remaining[max(0, int(y1) - 1) : foot_y + 1, max(0, int(x1)) : int(x2) + 1] = 0
        return boxes

    def _foot_from_head(self, cx: float, top: float, bottom: float) -> float:
        """Legs often blend into the floor; if the box is clearly too short for a player standing
        at its bottom, place the feet one expected body height below the head instead."""
        foot = bottom
        for _ in range(3):
            eh = self.exp_h(cx, foot)
            if eh <= 0 or bottom - top >= eh * 0.88:
                return foot
            foot = max(bottom, top + eh)
        return foot

    def detect(self, frames: list[U8]) -> list[list[Detection]]:
        out = []
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        tall = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 5))
        inv = 1 / self.scale
        for frame in frames:
            lab = cv2.cvtColor(self._small(frame), cv2.COLOR_BGR2LAB)
            if self.background is None:
                self._update(lab, None)
            assert self.background is not None
            diff = cv2.absdiff(lab, self.background).astype(np.float32)
            dist = cv2.sqrt(diff[:, :, 0] ** 2 * 0.5 + diff[:, :, 1] ** 2 + diff[:, :, 2] ** 2)
            fg: U8 = ((dist > self.threshold) & (self.mask > 0)).astype(np.uint8) * 255
            fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, kernel)
            fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, tall)
            self._update(lab, cv2.dilate(fg, kernel, iterations=3))
            n, labels, stats, _ = cv2.connectedComponentsWithStats(fg, connectivity=8)
            dets: list[Detection] = []
            for i in range(1, n):
                x, y, w, h, area = (int(v) for v in stats[i])
                if area < 12 or h < 5:
                    continue
                eh = self.exp_h(x + w / 2, y + h)
                if eh <= 0 or h < eh * 0.4:
                    continue
                blob = (labels[y : y + h, x : x + w] == i).astype(np.uint8) * 255
                for x1, y1, x2, y2, score in self._split(blob, x, y):
                    y2 = self._foot_from_head((x1 + x2) / 2, y1, y2)
                    dets.append(Detection(x1 * inv, y1 * inv, x2 * inv, y2 * inv, score))
            out.append(dets)
        return out


class OnnxDetector:
    """Generic batched ONNX detector. Expects outputs [batch, n, 6] = x1, y1, x2, y2, score, class
    in pixels of the network input (letterboxed square). Classes map via `labels`."""

    source = "model"

    def __init__(
        self,
        model_path: Path,
        input_size: int = 640,
        labels: dict[int, str] | None = None,
        score_threshold: float = 0.35,
        batch: int = 8,
    ) -> None:
        import onnxruntime as ort

        providers = [
            p
            for p in ("CUDAExecutionProvider", "CPUExecutionProvider")
            if p in ort.get_available_providers()
        ]
        from handball_vision.onnx_options import session_options

        self.session = ort.InferenceSession(str(model_path), session_options(), providers=providers)
        self.input_name = self.session.get_inputs()[0].name
        self.size = input_size
        self.labels = labels or {0: "person", 1: "goalkeeper", 2: "referee", 3: "ball"}
        self.threshold = score_threshold
        self.batch = batch

    def _letterbox(self, frame: U8) -> tuple[NDArray[np.float32], float, tuple[int, int]]:
        h, w = frame.shape[:2]
        scale = self.size / max(h, w)
        nw, nh = round(w * scale), round(h * scale)
        canvas = np.full((self.size, self.size, 3), 114, np.uint8)
        top, left = (self.size - nh) // 2, (self.size - nw) // 2
        canvas[top : top + nh, left : left + nw] = cv2.resize(frame, (nw, nh))
        x = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).astype(np.float32).transpose(2, 0, 1) / 255.0
        return x, scale, (left, top)

    def detect(self, frames: list[U8]) -> list[list[Detection]]:
        out: list[list[Detection]] = []
        for start in range(0, len(frames), self.batch):
            chunk = frames[start : start + self.batch]
            prepared = [self._letterbox(f) for f in chunk]
            batch = np.stack([p[0] for p in prepared])
            (raw,) = self.session.run(None, {self.input_name: batch})[:1]
            for (_, scale, (left, top)), rows in zip(prepared, raw, strict=True):
                dets = []
                for x1, y1, x2, y2, score, cls in rows:
                    if score < self.threshold:
                        continue
                    dets.append(
                        Detection(
                            (x1 - left) / scale,
                            (y1 - top) / scale,
                            (x2 - left) / scale,
                            (y2 - top) / scale,
                            float(score),
                            self.labels.get(int(cls), "person"),
                        )
                    )
                out.append(dets)
        return out


def _yolox_grid(
    size: int, width: int | None = None
) -> tuple[NDArray[np.float32], NDArray[np.float32]]:
    """Grid cell offsets and strides of the YOLOX heads for an input of `size` rows and `width`
    columns (square when `width` is None), in the order of the model output."""
    grids, strides = [], []
    for stride in (8, 16, 32):
        rows, cols = size // stride, (width or size) // stride
        yv, xv = np.meshgrid(np.arange(rows), np.arange(cols), indexing="ij")
        grids.append(np.stack([xv, yv], -1).reshape(-1, 2))
        strides.append(np.full((rows * cols, 1), stride))
    return np.concatenate(grids).astype(np.float32), np.concatenate(strides).astype(np.float32)


# YOLOX is fully convolutional (its reshapes use -1), so the same weights run on a wide input. A
# 16:9 proxy letterboxed into 640 x 640 is 44 % grey padding; at 640 x 384 the detector took 71
# instead of 115 ms per frame on 2 cores, with 3513 of 3535 people matched (IoU >= 0.5, median
# 0.998) on 300 frames of the dev clip Horgen H1 (docs/plans/produkt-analyse-integration.md,
# «Laufzeit der Analyse auf der CPU»).
FIT_ASPECT = True


def _input_shape(h: int, w: int, size: int) -> tuple[int, int]:
    """Rows and columns of the model input for an h x w frame: the long side scaled to `size`,
    the short side rounded up to a multiple of 32 (the largest stride); square for portrait."""
    if w < h:
        return size, size
    rows = min(size, max(32, int(np.ceil(size * h / w / 32)) * 32))
    return rows, size


class YoloxDetector:
    """YOLOX (Megvii, Apache-2.0 code and COCO weights) exported to ONNX, CPU or CUDA.

    The official exports take a 640 x 640 BGR image in 0..255 (letterboxed at the top left) and
    return raw grid outputs [1, 8400, 85]; decoding (grid, stride, exp), objectness x class score
    and per-class NMS happen here. Only COCO "person" (0) and "sports ball" (32) are kept. The
    model card is ml/models/yolox-coco.md.
    """

    source = "model"

    def __init__(
        self,
        model_path: Path,
        input_size: int = 640,
        person_threshold: float = 0.3,
        ball_threshold: float = 0.15,
        threads: int | None = None,
    ) -> None:
        import onnxruntime as ort

        from handball_vision.onnx_options import session_options

        options = session_options(threads)
        providers = [
            p
            for p in ("CUDAExecutionProvider", "CPUExecutionProvider")
            if p in ort.get_available_providers()
        ]
        self._ort, self._options, self._providers = ort, options, providers
        self._path = Path(model_path)
        self.session = ort.InferenceSession(str(model_path), options, providers=providers)
        self.input_name = self.session.get_inputs()[0].name
        self.size = input_size
        self.thresholds = {0: person_threshold, 32: ball_threshold}
        self.grid, self.stride = _yolox_grid(input_size)
        self.model = Path(model_path).stem
        # wide inputs (FIT_ASPECT): one session and grid per input shape, made on first use
        self._shapes: dict[tuple[int, int], tuple[Any, NDArray[np.float32], NDArray[np.float32]]]
        self._shapes = {(input_size, input_size): (self.session, self.grid, self.stride)}

    def _for_shape(
        self, rows: int, cols: int
    ) -> tuple[Any, NDArray[np.float32], NDArray[np.float32]]:
        """Session, grid and strides for an input of rows x cols; the square model when the
        export cannot be redeclared (no `onnx` package)."""
        key = (rows, cols)
        if key not in self._shapes:
            try:
                import onnx

                model = onnx.load(str(self._path))
                dims = model.graph.input[0].type.tensor_type.shape.dim
                dims[2].dim_value, dims[3].dim_value = rows, cols
                del model.graph.value_info[:]  # shapes of the square export
                model.graph.output[0].type.tensor_type.shape.dim[1].dim_param = "anchors"
                session = self._ort.InferenceSession(
                    model.SerializeToString(), self._options, providers=self._providers
                )
                self._shapes[key] = (session, *_yolox_grid(rows, cols))
            except ImportError:
                square = self._shapes[(self.size, self.size)]
                self._shapes[key] = square
        return self._shapes[key]

    def _prepare(
        self, frame: U8, shape: tuple[int, int] | None = None
    ) -> tuple[NDArray[np.float32], float]:
        h, w = frame.shape[:2]
        rows, cols = shape or (self.size, self.size)
        r = min(rows / h, cols / w)
        canvas = np.full((rows, cols, 3), 114, np.uint8)
        nh, nw = round(h * r), round(w * r)
        canvas[:nh, :nw] = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR)
        return canvas.transpose(2, 0, 1)[None].astype(np.float32), r

    def detect(self, frames: list[U8]) -> list[list[Detection]]:
        out: list[list[Detection]] = []
        for frame in frames:
            h, w = frame.shape[:2]
            shape = _input_shape(h, w, self.size) if FIT_ASPECT else (self.size, self.size)
            session, grid, stride = self._for_shape(*shape)
            if session is self.session:  # square (or no onnx to redeclare the input)
                shape = (self.size, self.size)
            x, r = self._prepare(frame, shape)
            raw = session.run(None, {self.input_name: x})[0][0]
            xy = (raw[:, :2] + grid) * stride
            wh = np.exp(np.clip(raw[:, 2:4], -10, 10)) * stride
            boxes = np.concatenate([xy - wh / 2, xy + wh / 2], axis=1) / r
            dets: list[Detection] = []
            for cls, threshold in self.thresholds.items():
                scores = raw[:, 4] * raw[:, 5 + cls]
                keep = scores > threshold
                if not keep.any():
                    continue
                b, sc = boxes[keep], scores[keep]
                idx = cv2.dnn.NMSBoxes(
                    np.column_stack([b[:, :2], b[:, 2:] - b[:, :2]]).tolist(),
                    sc.tolist(),
                    threshold,
                    0.5,
                )
                for i in np.array(idx, dtype=int).ravel():
                    x1, y1, x2, y2 = (float(v) for v in b[i])
                    dets.append(
                        Detection(x1, y1, x2, y2, float(sc[i]), "person" if cls == 0 else "ball")
                    )
            out.append(dets)
        return out


def filter_on_court(
    calib: Calibration,
    dets: list[Detection],
    margin_m: float = 1.5,
    min_height_ratio: float = 0.45,
    max_height_ratio: float = 2.2,
) -> list[Detection]:
    """Keep people whose feet stand on the court (plus a margin) and whose box height fits a
    standing person at that spot: drops spectators, the bench and people cut by the railing."""
    people = [d for d in dets if d.cls != "ball"]
    if not people:
        return []
    feet = foot_positions(calib, people)
    with np.errstate(all="ignore"):
        expected = expected_height_grid(
            calib, np.array([d.foot[0] for d in people]), np.array([d.foot[1] for d in people])
        ).ravel()
    keep: list[Detection] = []
    frame_h = calib.image_size[1]
    for d, (x, y), e in zip(people, feet, expected, strict=True):
        if d.y2 >= frame_h - 3:  # feet cut off by the frame edge: the foot point is wrong
            continue
        if not (np.isfinite(x) and np.isfinite(y)):
            continue
        if not (-margin_m <= x <= 40 + margin_m and -margin_m <= y <= 20 + margin_m):
            continue
        if e > 0 and not (min_height_ratio * e <= d.height <= max_height_ratio * e):
            continue
        keep.append(d)
    return keep


class MovingBackgroundDetector(BackgroundDetector):
    """Background subtraction for a moving camera: call `set_frame(i)` before `detect`."""

    def __init__(
        self,
        canvas_calib: Calibration,
        canvas_background: U8,
        motion: Any,  # handball_vision.motion.CameraMotion (no import cycle)
        threshold: float = 26.0,
        scale: float = 0.5,
    ) -> None:
        self.canvas_calib = canvas_calib
        self.canvas_background = canvas_background
        self.motion = motion
        self.scale = scale
        self.threshold = threshold
        w, h = motion.frame_size
        self.size = (round(w * scale), round(h * scale))
        self.calib = canvas_calib
        self.mask = np.zeros((self.size[1], self.size[0]), np.uint8)
        self.background = None
        self._bg_f = np.zeros(0, np.float32)
        self._exp = np.zeros((self.size[1], self.size[0] // 16 + 1))

    def frame_calibration(self, index: int) -> Calibration | None:
        h = self.motion.canvas_to_frame(index)
        if h is None:
            return None
        return Calibration(
            h @ self.canvas_calib.homography,
            self.canvas_calib.confidence,
            self.canvas_calib.reprojection_px,
            self.canvas_calib.source,
            self.motion.frame_size,
        )

    def set_frame(self, index: int) -> Calibration | None:
        """Prepare court mask, expected heights and background for frame `index`."""
        calib = self.frame_calibration(index)
        rendered = self.motion.render_from_canvas(self.canvas_background, index, self.scale)
        if calib is None or rendered is None:
            return None
        self.calib = calib
        bg, valid = rendered
        mask = cv2.resize(court_mask(calib), self.size, interpolation=cv2.INTER_NEAREST)
        self.mask = cv2.bitwise_and(mask, cv2.erode(valid, np.ones((5, 5), np.uint8)))
        self._exp = self._expected_height_table()
        self.background = cv2.cvtColor(bg, cv2.COLOR_BGR2LAB)
        self._bg_f = self.background.astype(np.float32)
        return calib

    def warm_up(self, frames: list[U8]) -> None:  # background comes from the panorama
        return None

    def _update(self, lab: U8, foreground: U8 | None) -> None:
        return None


def foot_positions(calib: Calibration, dets: list[Detection]) -> NDArray[np.float64]:
    if not dets:
        return np.zeros((0, 2))
    return geometry.apply(calib.inverse, np.array([d.foot for d in dets]))
