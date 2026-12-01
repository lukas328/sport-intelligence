"""Ball hrp3 (2026-11-30, distillation, plan docs/plans/ballnetz-ohne-deepsport.md): hrp1 with the mined
tiles of hr1 + hrp1 instead of those of the round-3 net.

The hrp1 kernel (pulled from Kaggle, all data including DeepSport and TeamTrack) with one data change:
the kernel source `handball-ball-mine` (round-3 net, 6 halls, Uznach and Leimental among them) is
replaced by `handball-ml-mine-hrp` (`mine_hrp_push.py`: hr1 + hrp1 ensemble over the segment library,
test, validation and test-1 halls excluded). The OWLv2 check of the mined tiles stays as it is, its
budget goes from 0.5 to 1.0 h because the new set is larger. Everything else as hrp1: BallHRP from
ImageNet, mix, budget 9.5 h, exclusions.

    kaggle kernels pull lukasde1000/handball-ball-hrp1 -p HRP1 -m
    python ml/ball/kaggle/train_hrp3_push.py HRP1 WORKDIR     # then: kaggle kernels push -p WORKDIR
"""

import json
import sys
from pathlib import Path

hrp1, work = Path(sys.argv[1]), Path(sys.argv[2])
work.mkdir(parents=True, exist_ok=True)
slug = "handball-ml-hrp3"
src = (hrp1 / "handball-ball-hrp1.py").read_text()


def rep(old: str, new: str) -> None:
    global src
    n = src.count(old)
    if n != 1:
        raise SystemExit(f"anchor found {n} times: {old[:70]!r}")
    src = src.replace(old, new)


rep("PER_TRK=6, BUDGET_H=0.5,", "PER_TRK=6, BUDGET_H=1.0,")
for a in ("ball_hrp1", "hrp1_out", "hrp1_stats", "hrp1_review_"):
    src = src.replace(a, a.replace("hrp1", "hrp3"))
assert "hrp1_" not in src.replace("ball_hrp1", ""), "left-over hrp1 output name"
src = '"""Ball hrp3: hrp1 with the mined tiles of hr1 + hrp1 (train_hrp3_push.py)."""\n' + src
(work / f"{slug}.py").write_text(src)
meta = json.loads((hrp1 / "kernel-metadata.json").read_text())
ks = meta["kernel_sources"]
assert "lukasde1000/handball-ball-mine" in ks
meta["kernel_sources"] = [k for k in ks if k != "lukasde1000/handball-ball-mine"] + ["lukasde1000/handball-ml-mine-hrp"]
meta.update(id=f"lukasde1000/{slug}", title=slug.replace("-", " "), code_file=f"{slug}.py")
meta.pop("id_no", None)
(work / "kernel-metadata.json").write_text(json.dumps(meta, indent=1))
print(work, slug, "written")
