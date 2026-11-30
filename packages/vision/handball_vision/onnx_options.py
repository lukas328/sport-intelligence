"""Session options shared by the ONNX models of the analysis (YOLOX, ball net, shirt numbers,
ReID, roles).

ONNX Runtime's threads spin (busy-wait) between two runs by default. With several sessions taking
turns on a small CPU (YOLOX and the shirt numbers on every 3rd frame), the spinning threads of
one session take the cores from the next: on 2 cores, 60 s of video with numbers took 201 s with
spinning and 165 s without (plan «Laufzeit der Analyse auf der CPU», ORT check 2026-11-30). A
single session runs as fast either way; the outputs do not change."""

from __future__ import annotations

from typing import Any

NO_SPIN = {"session.intra_op.allow_spinning": "0", "session.inter_op.allow_spinning": "0"}


def session_options(threads: int | None = None) -> Any:
    """`onnxruntime.SessionOptions` without spinning; `threads`: intra-op threads (None: ORT's
    default, one per core)."""
    import onnxruntime as ort

    options = ort.SessionOptions()
    if threads:
        options.intra_op_num_threads = threads
    for key, value in NO_SPIN.items():
        options.add_session_config_entry(key, value)
    return options
