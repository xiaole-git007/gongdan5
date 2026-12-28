"""Run both service implementations against the exact same frozen release."""

import argparse, base64, json, os, platform, runpy, sys, time
from datetime import datetime, timezone
from pathlib import Path
from collections import Counter

for env in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[env] = "1"
sys.dont_write_bytecode = True
from freeze import EVAL, ROOT, csvrows, dump, pcm, sha
from fit import calibrate
import numpy as np
from scipy.stats import rankdata

MANIFEST = "cb63865041b3646888c644e118644d1a569740c1e8082fd118e578b61ea147ad"
SPLITS = "6abce4145f03dee1f84968f1cda1e2e1fb64ad7545f3cc52aaa53c99dcde6723"
CODES = [
    "evaluation/calibration/audio_v30.py",
    "services/audio-service/main.py",
    "services/visual-service/main.py",
    "services/dsp.py",
    "evaluation/run.py",
    "evaluation/fit.py",
    "evaluation/freeze.py",
]
MODELS = [
    "models/pump.onnx",
    "models/fusion.json",
    "models/d05.sha256",
    "models/audio_v31.json",
    "models/threshold.json",
    "models/cast.npz",
    "models/resnet50-11ad3fa6.pth",
]


def digest(f):
    p = ROOT / f
    data = p.read_bytes()
    return sha(
        data.replace(b"\r\n", b"\n")
        if p.suffix in (".json", ".py", ".csv", ".sha256")
        else data
    )


def check():
    if (
        digest("evaluation/test.json") != MANIFEST
        or digest("evaluation/partitions.csv") != SPLITS
    ):
        raise ValueError("固定清单或分区有变，请核实")
    rows = json.loads((EVAL / "test.json").read_text("utf8"))
    splits = csvrows(EVAL / "partitions.csv")
    if len(set(r["digest"] for r in splits)) != len(splits) or len(
        set(r["id"] for r in splits)
    ) != len(splits):
        raise ValueError("训练、验证或测试含重复样本")
    if {r["sample"] for r in csvrows(EVAL / "calibration/validation.csv")} != {
        r["id"] for r in splits if r["kind"] == "audio" and r["split"] == "valid"
    }:
        raise ValueError("校准分区异常")
    if calibrate() != json.loads((ROOT / "models/audio_v31.json").read_text("utf8")):
        raise ValueError("校准文件与验证数据不符")
    if {(r["id"], r["kind"], r["source_digest"]) for r in rows} != {
        (r["id"], r["kind"], r["digest"]) for r in splits if r["split"] == "test"
    }:
        raise ValueError("评测范围与固定测试集不一致")
    for r in rows:
        read(r)
    return rows


def read(row):
    data = (ROOT / row["path"]).read_bytes()
    source = pcm(data) if row["kind"] == "audio" else sha(data)
    if (
        row["label"] not in (0, 1)
        or source != row["source_digest"]
        or sha(data) != row["sha256"]
    ):
        raise ValueError("媒体或标签异常 " + row["id"])
    return data


def metrics(rows):
    y = np.array([x["label"] for x in rows], int)
    p = np.array([x["pred"] for x in rows], int)
    s = np.array([x["score"] for x in rows])
    review = np.array([bool(x["reasons"]) for x in rows])
    tn, fp, fn, tp = map(int, np.bincount(y * 2 + p, minlength=4))
    pos, neg = tp + fn, tn + fp
    auc = (rankdata(s)[y == 1].sum() - pos * (pos + 1) / 2) / (pos * neg)
    return dict(
        version=rows[0]["version"],
        n=len(rows),
        tp=tp,
        tn=tn,
        fp=fp,
        fn=fn,
        accuracy=(tp + tn) / len(y),
        precision=tp / max(tp + fp, 1),
        recall=tp / pos,
        f1=2 * tp / (2 * tp + fn + fp),
        auc=float(auc),
        review=int(review.sum()),
        unreviewed_fn=int(((y == 1) & (p == 0) & ~review).sum())
        if rows[0]["kind"] == "audio"
        else None,
    )


def record(x, r, b):
    p = int(r["status"] in ("异常", "NG"))
    if p != int(r["score"] >= r["threshold"]) or not 0 <= r["score"] <= 1:
        raise ValueError("分值与判定不符 " + x["id"])
    return {
        **x,
        "pred": p,
        "score": r["score"],
        "threshold": r["threshold"],
        "version": r["version"],
        "confidence": r["confidence"],
        "reasons": r.get("reasons", []),
        "secondary": b,
    }


def run(out):
    start = time.perf_counter()
    print("检查 QC05-v1 样本、分区和校准参数", flush=True)
    rows = check()
    out.mkdir(exist_ok=True, parents=True)
    os.environ["YOLO_CONFIG_DIR"] = str(out / "yolo")
    (out / "yolo").mkdir(exist_ok=True)
    os.environ["YOLO_OFFLINE"] = "true"
    before = []
    after = []
    modules = []
    changed = []
    for kind, name, old, new in [
        ("audio", "水泵音频", CODES[0], CODES[1]),
        ("cast", "铸件分类", CODES[2], CODES[2]),
    ]:
        first = runpy.run_path(old)["predict"]
        second = runpy.run_path(new)["predict"] if old != new else first
        subset = [r for r in rows if r["kind"] == kind]
        for i, x in enumerate(subset, 1):
            data = base64.b64encode(read(x)).decode()
            request = (
                {"audio": data}
                if kind == "audio"
                else {"image": data, "kind": "cast", "measure": {}}
            )
            r1 = first(request)
            r2 = second(request)
            b = r2.get("secondary")
            if kind == "audio" and abs(r1["score"] - r2["base_score"]) > 1e-6:
                raise ValueError("原始分数发生漂移 " + x["id"])
            u = record(x, r1, b)
            v = record(x, r2, b)
            before.append(u)
            after.append(v)
            if u["pred"] != v["pred"]:
                changed.append(
                    dict(
                        id=x["id"],
                        label=x["label"],
                        before=u["pred"],
                        after=v["pred"],
                        before_score=u["score"],
                        after_score=v["score"],
                        threshold=v["threshold"],
                    )
                )
            if i % 100 == 0 or i == len(subset):
                print(name, i, "/", len(subset), flush=True)
        module = dict(
            key=kind,
            name=name,
            before=metrics(before[-len(subset) :]),
            after=metrics(after[-len(subset) :]),
        )
        modules.append(module)
        print(json.dumps(module, ensure_ascii=False), flush=True)
    import torch, onnxruntime, scipy, cv2

    summary = dict(
        dataset="QC05-v1",
        sha256=MANIFEST,
        partitions_sha256=SPLITS,
        n=len(rows),
        modules=modules,
        changed=changed,
        method="标准化分支超过验证集正常样本的 99.5% 分位数时，将超出部分的 25% 加入音频分数。补判仍须复听。铸件模型保持不变。",
        generated=datetime.now(timezone.utc).isoformat(),
        seconds=round(time.perf_counter() - start, 3),
        models={k: digest(k) for k in MODELS},
        code={k: digest(k) for k in CODES},
        environment=dict(
            python=platform.python_version(),
            numpy=np.__version__,
            scipy=scipy.__version__,
            onnxruntime=onnxruntime.__version__,
            torch=torch.__version__,
            opencv=cv2.__version__,
            device="cuda" if torch.cuda.is_available() else "cpu",
        ),
    )
    for key, obj in [("before", before), ("after", after), ("summary", summary)]:
        temp = out / (key + ".tmp")
        dump(temp, obj)
        temp.replace(out / (key + ".json"))
    print("完成", out, "用时", summary["seconds"], "秒")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runtime/evaluation")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    if args.check:
        print(Counter((x["kind"], x["label"]) for x in check()))
    else:
        run(out)
