"""The ball net alone on a T4 (Kaggle), with decoding, on 5 min of a real game: the measurement
behind the hybrid way (docs/plans/modal-gpu.md). Configs: hrp1 fp16_u8 at 960 and 1280 px,
hr1+hrp1 at 1280 px; every 3rd frame (HB_BALL_EVERY=3), product BallCandidates (worker thread,
batch 8). Also decode alone. Result: /kaggle/working/hybrid.json.

Pushed as kernel lukasde1000/handball-hybrid-ballnet-t4 (GPU T4, internet) with the datasets
handball-hybrid-bench-code (packages/vision/handball_vision and ml/ball/*.py, zipped),
handball-ball-hrmodels and handball-segs-l10. TEST PHASE: hr1/hrp1 contain DeepSport data.
"""
import glob, json, os, shutil, subprocess, sys, time, zipfile
from pathlib import Path

W = Path("/kaggle/working"); T = Path("/tmp/hb"); T.mkdir(exist_ok=True)
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "onnxruntime-gpu>=1.22", "av>=14",
                "onnx>=1.18", "onnxconverter-common>=1.16"], check=True)
code = Path(glob.glob("/kaggle/input/**/handball-hybrid-bench-code", recursive=True)[0])
for z in code.glob("*.zip"):
    zipfile.ZipFile(z).extractall(T / "code")
for d in code.iterdir():
    if d.is_dir():
        shutil.copytree(d, T / "code" / d.name, dirs_exist_ok=True)
sys.path[:0] = [str(T / "code"), str(T / "code" / "ball")]
print(os.listdir(T / "code"), flush=True)

import onnxruntime as ort
try:
    ort.preload_dlls()
except Exception as e:
    print("preload_dlls", e)
print("ort", ort.__version__, ort.get_available_providers(), flush=True)
gpu = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], capture_output=True, text=True).stdout.strip()
cpus = os.cpu_count()

# models: export from the training checkpoints as the product files (fp16, then uint8 input)
mdir = T / "models"; mdir.mkdir(exist_ok=True)
pts = {Path(p).name: p for p in glob.glob("/kaggle/input/**/ball_hr*1.pt", recursive=True)}
ball = T / "code" / "ball"
for name, kind in (("ball_hrp1", "hrp"), ("ball_hr1", "hr")):
    subprocess.run([sys.executable, str(ball / "export_onnx.py"), pts[name + ".pt"], kind,
                    str(mdir / f"{name}.onnx"), "--fp16"], check=True, cwd=str(ball))
subprocess.run([sys.executable, str(ball / "onnx_u8.py"), str(mdir / "ball_hrp1_fp16.onnx"),
                str(mdir / "ball_hrp1_fp16_u8.onnx")], check=True, cwd=str(ball))

# 5 min proxy as the product makes it (1280 px, 25 fps, x264 crf 26)
segs = sorted(glob.glob("/kaggle/input/**/AT_Cup_Feldkirch_Bregenz_2021_s[01].mp4", recursive=True))
(T / "list.txt").write_text("".join(f"file '{s}'\n" for s in segs))
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(T / "list.txt"),
                "-t", "300", "-vf", "scale=1280:-2,fps=25", "-an", "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "26", "-pix_fmt", "yuv420p", str(T / "proxy.mp4")], check=True)

from handball_vision.ballnet import BallCandidates, BallNet
from handball_vision.video_io import _open, iter_frames

_, _, fps, total = _open(T / "proxy.mp4")
res = {"gpu": gpu, "cpus": cpus, "fps": fps, "frames": total, "video_s": total / fps, "runs": {}}
t0 = time.perf_counter(); n = 0
for f in iter_frames(T / "proxy.mp4"):
    n += 1
res["decode_s"] = round(time.perf_counter() - t0, 1)
print("decode", res["decode_s"], n, flush=True)

configs = [("hrp1_960", ["ball_hrp1_fp16_u8.onnx"], 960), ("hrp1_1280", ["ball_hrp1_fp16_u8.onnx"], 1280),
           ("hr1+hrp1_1280", ["ball_hr1_fp16.onnx", "ball_hrp1_fp16_u8.onnx"], 1280)]
for name, files, width in configs:
    net = BallNet([mdir / f for f in files], width=width)
    assert net.sessions[0].get_providers()[0] == "CUDAExecutionProvider", net.sessions[0].get_providers()
    net.run([[f] * 3 for f in [next(iter_frames(T / "proxy.mp4"))]] * 8)  # warm-up
    t0 = time.perf_counter()
    bc = BallCandidates(net, fps, every=3, batch=8)
    for i, f in enumerate(iter_frames(T / "proxy.mp4")):
        bc.add(i, f)
    bc.finish()
    wall = time.perf_counter() - t0
    r = {"wall_s": round(wall, 1), "net_busy_s": round(bc.busy_s, 1), "centres": len(bc.result),
         "frames_per_s": round(n / wall, 1), "x_video": round(wall / res["video_s"], 3),
         "with_cand": sum(1 for v in bc.result.values() if v)}
    res["runs"][name] = r
    print(name, r, flush=True)
    del net
(W / "hybrid.json").write_text(json.dumps(res, indent=1))
print(json.dumps(res, indent=1))
