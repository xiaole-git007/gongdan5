"""诊断旧策略、未采用的敏感性试算和独立验证。不能据此选取测试集最优阈值。"""

import argparse, json
from run import ROOT, EVAL, csvrows, dump, metrics, np
from fit import calibrate


def study():
    cfg = calibrate()
    rows = [
        x
        for x in json.loads((EVAL / "results/before.json").read_text("utf8"))
        if x["kind"] == "audio"
    ]
    t = cfg["base_threshold"]
    result = {}
    for ratio in [0, 0.7, 0.75, 0.8, 0.85, 0.9]:
        pred = [
            {
                **r,
                "pred": int(
                    r["pred"]
                    or r["score"] >= ratio * t
                    and r["secondary"] >= cfg["secondary_cutoff"]
                ),
            }
            for r in rows
        ]
        m = metrics(pred)
        result[str(ratio)] = {
            k: m[k] for k in ["tp", "fp", "fn", "recall", "precision", "f1"]
        }
    cast = json.loads((EVAL / "calibration/cast_valid.json").read_text("utf8"))
    if {r["id"] for r in cast} != {
        r["id"]
        for r in csvrows(EVAL / "partitions.csv")
        if r["split"] == "val" and r["kind"] == "cast"
    }:
        raise ValueError("D03 验证集缺失")
    threshold = json.loads((ROOT / "models/threshold.json").read_text("utf8"))[
        "threshold"
    ]
    validation = {}

    def tab(y, pred):
        tp = int((y * pred).sum())
        fp = int(((1 - y) * pred).sum())
        fn = int((y * (~pred)).sum())
        return dict(
            n=len(y),
            tp=tp,
            fp=fp,
            fn=fn,
            f2=5 * tp / (5 * tp + fp + 4 * fn),
            f1=2 * tp / (2 * tp + fp + fn),
        )

    y, s, f = np.array(
        [[float(r[k]) for r in cast] for k in ("label", "score", "flip")]
    )
    validation["cast"] = dict(
        original=tab(y, s >= threshold), tta=tab(y, (s + f) / 2 >= threshold)
    )
    v = csvrows(EVAL / "calibration/validation.csv")
    y, s, b = np.array(
        [[float(r[k]) for r in v] for k in ("label", "score", "standard")]
    )
    adjusted = s + cfg["compensation_weight"] * np.maximum(
        0, b - cfg["secondary_cutoff"]
    )
    validation["audio"] = dict(original=tab(y, s >= t), adjusted=tab(y, adjusted >= t))
    return dict(validation=validation, rejected_sensitivity=result)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=type(ROOT), default=ROOT / "runtime/experiments.json")
    path = p.parse_args().out
    path.parent.mkdir(exist_ok=True, parents=True)
    summary = study()
    dump(path, summary)
    print(json.dumps(summary, indent=2))
