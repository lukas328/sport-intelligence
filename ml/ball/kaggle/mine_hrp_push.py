"""Ball mining with hr1 + hrp1 (2026-11-30, distillation, plan docs/plans/ballnetz-ohne-deepsport.md).

The mined tiles in every training since round 6 (D10, `mine_gpu.py`) came from the round-3 net (about
65 to 70 % real balls, 6 halls). Since the course change of 30.11. distillation from hr1/hrp1 is
allowed. This kernel is `mine_gpu.py` with three changes:

- the net is the ensemble hr1 + hrp1 (mean of the sigmoids, as `eval_ball_test2.Ensemble` and the
  product), weights from the Kaggle dataset `handball-ball-hrmodels`;
- the input is the segment library (`handball-segs-*`), streamed frame by frame (no whole segment in
  memory), one segment per game per round in a seeded order, at most MAX_FRAMES frames per segment,
  so a budget stop leaves many halls rather than a few whole games;
- exclusions before anything is decoded: ball test 2 games and their home halls, the test-1 games
  (both copied from the hrp1 kernel), every game whose name holds a test-1 hall (Horgen, Leimental,
  Uznach, Eisenach, Wetzlar, Cottbus; this covers the 17 `ball_val1` games, all HSG Leimental), the
  `ball_val1` games by name, the shot end-test segments' games, `ml/data/not_handball.json`.

Output in the format the training kernels read (`mined_<seg>.json` + `mined/mine_*.jpg`), at most
PER_TRK_SAVE tiles per tracklet (the training checks 6 per tracklet with OWLv2).

    kaggle kernels pull lukasde1000/handball-ball-hrp1 -p HRP1      # exclusion lists
    python ml/ball/kaggle/mine_hrp_push.py HRP1 WORKDIR [--small]   # then: kaggle kernels push -p WORKDIR
"""

import json
import re
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
root = here.parents[2]
hrp1, work = Path(sys.argv[1]), Path(sys.argv[2])
work.mkdir(parents=True, exist_ok=True)
slug = "handball-ml-mine-hrp"

k = (hrp1 / "handball-ball-hrp1.py").read_text()
a, b = k.index("TEST_FRAMES = {"), k.index("\ndef where(")
excl = k[a:b]
for need in ("def test_game(", "TEST2 = set(", "TEST2_HOMES = set(", "def norm("):
    assert need in excl, need

val1 = sorted({r["game"] for r in json.loads((root / "ml/gold/data/ball_val1_labels.json").read_text())["labels"]})
marks = json.loads((root / "ml/gold/data/shot_endtest_marks.json").read_text())["segments"]
endtest = sorted({re.sub(r"_s\d+$", "", s) for s in marks})
not_hb = sorted(json.loads((root / "ml/data/not_handball.json").read_text())["games"])

mine = (here / "mine_gpu.py").read_text()
head = mine[: mine.index("class BallNet3(nn.Module):")]
assert head.count(",torchvision\n") == 1
head = head.replace(",torchvision\n", "\n")  # only BallNet3 needed it
hr = (here.parent / "ballhr.py").read_text()
hr = hr[hr.index("def _bn") :]
hrp = (here.parent / "ballhrp.py").read_text()
hrp = "import timm\n" + hrp[hrp.index("class BallHRP") :]
motion = mine[mine.index("def local_motion(") : mine.index('dev="cuda"')]

body = r'''
import random, re
EXTRA_GAMES = set(VAL1 + ENDTEST + NOT_HB)
HALL_WORDS = ("horgen", "leimental", "uznach", "eisenach", "wetzlar", "cottbus")


def game_of(path):
    return re.sub(r"_s\d+$", "", os.path.basename(path).rsplit(".", 1)[0])


def excluded(path):
    g = game_of(path)
    return g in EXTRA_GAMES or any(w in g.lower() for w in HALL_WORDS) or test_game(path)


dev = "cuda" if torch.cuda.is_available() else "cpu"
ngpu = torch.cuda.device_count()
print("device", dev, "GPUs", ngpu, flush=True)
W1 = glob.glob("/kaggle/input/**/ball_hr1.pt", recursive=True)[0]
W2 = glob.glob("/kaggle/input/**/ball_hrp1.pt", recursive=True)[0]
d1 = "cuda:0" if dev == "cuda" else "cpu"
d2 = "cuda:1" if ngpu > 1 else d1
m1 = BallHR(); m1.load_state_dict(torch.load(W1, map_location="cpu", weights_only=True)); m1.eval().to(d1)
m2 = BallHRP(pretrained=False); m2.load_state_dict(torch.load(W2, map_location="cpu", weights_only=True)); m2.eval().to(d2)


def heat(x):
    """Mean of the two nets' sigmoids, N,H/4,W/4 on the CPU."""
    with torch.no_grad(), torch.autocast(device_type="cuda", dtype=torch.float16, enabled=dev == "cuda"):
        t = torch.from_numpy(x)
        h1 = torch.sigmoid(m1(t.to(d1).float()).float())
        h2 = torch.sigmoid(m2(t.to(d2).float()).float())
    return ((h1.cpu() + h2.cpu()) / 2)[:, 0].numpy()


OUT = "/kaggle/working/mined"; os.makedirs(OUT, exist_ok=True); T = 192; MOVE = 0.25
MAX_FRAMES = int(os.environ.get("MAX_FRAMES", "3000")); PER_TRK_SAVE = 8; B = 8
BUDGET_S = float(os.environ.get("BUDGET_H", "3.5")) * 3600; T0 = time.time()


def frames_of(path):
    cap = cv2.VideoCapture(path)
    n = 0
    while n < MAX_FRAMES:
        ok, f = cap.read()
        if not ok:
            break
        if f.shape[1] != 1280:
            f = cv2.resize(f, (1280, round(f.shape[0] * 1280 / f.shape[1])), interpolation=cv2.INTER_AREA)
        yield f
        n += 1
    cap.release()


def run(path):
    name = os.path.basename(path)[:-4]
    fps = cv2.VideoCapture(path).get(cv2.CAP_PROP_FPS) or 30
    G = 3 if fps > 40 else 2
    buf = {}; offs = {}; prev = None; off = np.zeros(2)
    peaks = []; motion = {}; tiles = {}; todo = []; h2 = w2 = None

    def flush(cs):
        x = np.stack([np.concatenate([cv2.cvtColor(buf[c + d][:h2, :w2], cv2.COLOR_BGR2RGB) for d in (-G, 0, G)], 2)
                      for c in cs]).transpose(0, 3, 1, 2)
        for c, h in zip(cs, heat(np.ascontiguousarray(x))):
            for _ in range(4):
                yx = np.unravel_index(h.argmax(), h.shape)
                if h[yx] < 0.08:
                    break
                px, py = yx[1] * 4 + 2, yx[0] * 4 + 2; trip = (buf[c - G], buf[c], buf[c + G])
                p = Peak(c, float(px + offs[c][0]), float(py + offs[c][1]), float(h[yx])); peaks.append(p)
                motion[(c, p.x, p.y)] = local_motion(trip, px, py)
                x0 = int(np.clip(px - 96, 0, w2 - T)); y0 = int(np.clip(py - 96, 0, h2 - T))
                tiles[(c, p.x, p.y)] = (cv2.imencode(".jpg", cv2.hconcat([t[y0:y0 + T, x0:x0 + T] for t in trip]),
                                                     [cv2.IMWRITE_JPEG_QUALITY, 90])[1], px - x0, py - y0)
                h[max(0, yx[0] - 6):yx[0] + 6, max(0, yx[1] - 6):yx[1] + 6] = 0

    n = 0
    for i, f in enumerate(frames_of(path)):
        if h2 is None:
            h2, w2 = f.shape[0] // 32 * 32, f.shape[1] // 32 * 32
        g = cv2.cvtColor(cv2.resize(f, None, fx=0.25, fy=0.25), cv2.COLOR_BGR2GRAY).astype(np.float32)
        if prev is not None:
            (dx, dy), _ = cv2.phaseCorrelate(prev, g); off = off + np.array([dx, dy]) * 4
        prev = g; offs[i] = off.copy(); buf[i] = f; n = i + 1
        c = i - G  # centre whose next frame just arrived
        if c >= G:
            todo.append(c)
        if len(todo) == B:
            flush(todo); lo = todo[-1] + 1 - G; todo = []
            for j in [j for j in buf if j < lo]:
                del buf[j]
    if todo:
        flush(todo)
    if not peaks:
        print(name, "frames", n, "no peaks", flush=True); return 0
    static = static_cells(peaks, fps, w2 / 80); kept = [p for p in peaks if (int(p.x // (w2 / 80)), int(p.y // (w2 / 80))) not in static]
    trs = link(kept, fps, max_speed=w2 * 0.9, radius=w2 / 160, max_gap=2); sel = []
    for t in trs:
        if len(t.peaks) < 6:
            continue
        xs = [p.x for p in t.peaks]; ys = [p.y for p in t.peaks]
        if max(max(xs) - min(xs), max(ys) - min(ys)) < w2 / 60:
            continue
        if np.mean([p.score for p in t.peaks]) < 0.15:
            continue
        if np.median([motion[(p.frame, p.x, p.y)] for p in t.peaks]) < MOVE:
            continue
        sel.append(t)
    items = []
    for j, t in enumerate(sel):
        ps = t.peaks if len(t.peaks) <= PER_TRK_SAVE else [t.peaks[round(q * (len(t.peaks) - 1) / (PER_TRK_SAVE - 1))] for q in range(PER_TRK_SAVE)]
        ms = round(float(np.mean([p.score for p in t.peaks])), 3)
        for p in ps:
            jpg, bx, by = tiles[(p.frame, p.x, p.y)]; fn = f"mine_{name}_{p.frame}_{j}.jpg"; open(f"{OUT}/{fn}", "wb").write(jpg.tobytes())
            items.append({"file": fn, "tracklet": f"{name}_{j}", "ball_in_tile": [int(bx), int(by)], "score": p.score, "vid": name,
                          "frame": p.frame, "motion": round(float(motion[(p.frame, p.x, p.y)]), 3), "trk_len": len(t.peaks), "trk_score": ms})
    json.dump(items, open(f"/kaggle/working/mined_{name}.json", "w"))
    print(name, "frames", n, "peaks", len(peaks), "tracklets", len(trs), "selected", len(sel), "tiles", len(items), flush=True)
    return len(items)


vids = sorted(glob.glob("/kaggle/input/**/*_s[0-9]*.mp4", recursive=True))
games = {}
for v in vids:
    games.setdefault(game_of(v), []).append(v)
drop = sorted(g for g, vs in games.items() if excluded(vs[0]))
for g in drop:
    del games[g]
print("segments", len(vids), "games", len(games) + len(drop), "excluded games", len(drop), drop, flush=True)
rng = random.Random(2026)
order = sorted(games); rng.shuffle(order)
for g in order:
    rng.shuffle(games[g])
done = {"segments": 0, "tiles": 0, "games": set(), "excluded": drop}
rnd = 0
while any(games.values()) and time.time() - T0 < BUDGET_S:
    for g in order:
        if not games[g] or time.time() - T0 > BUDGET_S:
            continue
        v = games[g].pop()
        try:
            done["tiles"] += run(v); done["segments"] += 1; done["games"].add(g)
        except Exception as e:
            print("failed", v, repr(e), flush=True)
        print("round", rnd, "elapsed", round(time.time() - T0), "segments", done["segments"], "tiles", done["tiles"], flush=True)
    rnd += 1
done["games"] = sorted(done["games"])
json.dump(done, open("/kaggle/working/mine_hrp_stats.json", "w"), indent=1)
print("done", {k: (len(v) if isinstance(v, list) else v) for k, v in done.items()}, flush=True)
'''

src = (
    '"""Ball mining with hr1 + hrp1 (mine_hrp_push.py)."""\n'
    + head
    + hr
    + "\n\n"
    + hrp
    + "\n\n"
    + motion
    + "\n"
    + excl
    + f"\nVAL1 = {val1!r}\nENDTEST = {endtest!r}\nNOT_HB = {not_hb!r}\n"
    + body
)
(work / f"{slug}.py").write_text(src)
segs = [f"lukasde1000/handball-segs-b0{i}" for i in range(1, 5)] + [f"lukasde1000/handball-segs-l{i:02d}" for i in range(1, 14)]
# --small: 6 datasets with the most different halls (AT/CH mix, CH regional, DE, AT/ES/FR/IT, NL,
# ES/FI/FR/NO/PT/SE/UK), for when the full set (17 datasets, about 30 GB) waits too long in the queue
if "--small" in sys.argv:
    segs = [f"lukasde1000/handball-segs-{d}" for d in ("l01", "l08", "l09", "l10", "l11", "l12")]
meta = {
    "id": f"lukasde1000/{slug}",
    "title": slug.replace("-", " "),
    "code_file": f"{slug}.py",
    "language": "python",
    "kernel_type": "script",
    "is_private": True,
    "enable_gpu": True,
    "enable_internet": False,
    "dataset_sources": ["lukasde1000/handball-ball-hrmodels", *segs],
    "kernel_sources": [],
    "competition_sources": [],
    "machine_shape": "NvidiaTeslaT4",
}
(work / "kernel-metadata.json").write_text(json.dumps(meta, indent=1))
print(work, slug, "written")
