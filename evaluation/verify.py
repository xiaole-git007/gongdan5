"""核验同集回放、逐条预测与代码版本。未指定 --rerun 时，自动执行一次独立复跑。"""

import argparse
import collections
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path
from run import ROOT, EVAL, CODES, MODELS, MANIFEST, SPLITS, check, digest, csvrows


def require(test, msg):
    if not test:
        raise ValueError(msg)


def load(path):
    return json.loads(path.read_text("utf8"))


def recount(rows):
    # Pairwise comparison with half credit for equal scores, independent of the evaluator's rank sum.
    buckets = collections.Counter((r["label"], r["pred"]) for r in rows)
    tn, fp, fn, tp = [buckets[k] for k in ((0, 0), (0, 1), (1, 0), (1, 1))]
    pos = [r["score"] for r in rows if r["label"] == 1]
    neg = [r["score"] for r in rows if r["label"] == 0]
    auc = sum((x > y) + 0.5 * (x == y) for x in pos for y in neg) / (
        len(pos) * len(neg)
    )
    return dict(
        n=len(rows),
        tn=tn,
        fp=fp,
        fn=fn,
        tp=tp,
        accuracy=(tp + tn) / len(rows),
        precision=tp / max(1, tp + fp),
        recall=tp / (tp + fn),
        f1=2 * tp / (2 * tp + fp + fn),
        auc=auc,
        review=sum(bool(r["reasons"]) for r in rows),
        unreviewed_fn=sum(
            1 for r in rows if not r["reasons"] and r["pred"] == 0 and r["label"] == 1
        )
        if rows[0]["kind"] == "audio"
        else None,
    )


def audit(path, data):
    meta = load(path / "summary.json")
    require(
        meta["n"] == len(data)
        and meta["sha256"] == MANIFEST
        and meta["partitions_sha256"] == SPLITS
        and meta["dataset"] == "QC05-v1",
        "测试集不一致",
    )
    modules = {r["key"]: r for r in meta["modules"]}
    require(set(modules) == {"cast", "audio"}, "评测模块遗漏")
    preds = {}
    for key in ("before", "after"):
        rows = load(path / (key + ".json"))
        require(len(rows) == len(data), "评测数量变化")
        for x, r in zip(data, rows):
            require(all(x[k] == r[k] for k in x), x["id"] + " 记录或标签漂移")
            require(
                0 <= r["score"] <= 1 and int(r["score"] >= r["threshold"]) == r["pred"],
                r["id"] + " 分类不一致",
            )
        for kind, module in modules.items():
            subset = [r for r in rows if r["kind"] == kind]
            require(
                all(x["version"] == module[key]["version"] for x in subset),
                "版本不一致",
            )
            for name, val in recount(subset).items():
                expected = module[key][name]
                require(
                    expected == val
                    if not isinstance(val, float)
                    else math.isclose(expected, val, abs_tol=1e-12, rel_tol=0),
                    f"{kind}/{key}/{name} 指标不符",
                )
        preds[key] = rows
    return meta, modules, preds


def near_duplicates(preds):
    # Keep the full test partition. The following is a separately labelled sensitivity analysis.
    neighbors = load(EVAL / "calibration/cast_neighbors.json")
    splits = {
        r["id"]: r["split"]
        for r in csvrows(EVAL / "partitions.csv")
        if r["kind"] == "cast"
    }
    require(
        len(neighbors) == 715
        and {n["sample"] for n in neighbors}
        == {uid for uid, split in splits.items() if split == "test"},
        "近邻清单与测试分区不符",
    )
    require(
        all(
            splits[n["nearest"]] in ("train", "val") and -1 <= n["correlation"] <= 1
            for n in neighbors
        ),
        "近邻参考分区不符",
    )
    filtered = {n["sample"] for n in neighbors if n["correlation"] >= 0.995}
    require(len(filtered) == 115, "近邻风险数改变")
    reports = [
        recount([r for r in group if r["kind"] == "cast" and r["id"] not in filtered])
        for group in preds.values()
    ]
    require(reports[0] == reports[1], "去近邻子集前后指标改变")
    print("D03 lower-similarity subset |", json.dumps(reports[0]), flush=True)


def verify(again):
    data = check()
    counts = collections.Counter((r["kind"], r["label"]) for r in data)
    require(
        counts
        == {("audio", 0): 1036, ("audio", 1): 102, ("cast", 0): 262, ("cast", 1): 453},
        "标签分布错误",
    )
    print(
        "TC05-009 PASS | QC05-v1 1853 files, D04 1036/102, D03 262/453 (normal/abnormal). 11489 distinct partition digests.",
        flush=True,
    )
    out = EVAL / "results"
    baseline, modules, preds = audit(out, data)
    near_duplicates(preds)
    print(
        "TC05-010 PASS | Accuracy, precision, recall, F1, pairwise AUC and confusion counts independently recomputed for all 4 evaluations.",
        flush=True,
    )
    cfg = load(ROOT / "models/audio_v31.json")
    changes = []
    for left, right in zip(preds["before"], preds["after"]):
        if left["kind"] == "cast":
            require(
                left["pred"] == right["pred"]
                and abs(left["score"] - right["score"]) < 1e-5,
                "铸件回归不一致",
            )
            continue
        expected = min(
            1,
            left["score"]
            + cfg["compensation_weight"]
            * max(0, left["secondary"] - cfg["secondary_cutoff"]),
        )
        require(
            abs(expected - right["score"]) < 1e-6
            and left["threshold"] == right["threshold"] == cfg["base_threshold"],
            "补偿不符合配置",
        )
        require(set(left["reasons"]) <= set(right["reasons"]), "原复核保护失效")
        if left["pred"] != right["pred"]:
            require(
                right["pred"] == 1
                and right["confidence"] is None
                and "标准化分支补判，需复听" in right["reasons"],
                "新增补判未送审",
            )
            changes.append(
                dict(
                    id=left["id"],
                    label=left["label"],
                    before=left["pred"],
                    after=right["pred"],
                    before_score=left["score"],
                    after_score=right["score"],
                    threshold=right["threshold"],
                )
            )
    require(
        changes == baseline["changed"]
        and len(changes) == 7
        and sum(c["label"] for c in changes) == 2
        and any(c["id"] == "D04_03092" for c in changes),
        "变化明细错误",
    )
    print(
        "TC05-011 PASS | 7 compensated decisions including D04_03092. 2 fewer misses, 5 additional false alerts. All 7 require review.",
        flush=True,
    )
    require(again.resolve() != out.resolve(), "请提供独立复跑目录")
    replay, replaymods, new = audit(again, data)
    require(baseline["generated"] != replay["generated"], "未发现独立复跑")
    for key in ("before", "after"):
        for x, y in zip(preds[key], new[key]):
            require(
                all(
                    x[k] == y[k]
                    for k in ("id", "pred", "version", "threshold", "reasons")
                )
                and abs(x["score"] - y["score"]) <= 1e-4,
                "复跑结果漂移 " + x["id"],
            )
        for kind in modules:
            for k in ("tp", "tn", "fp", "fn", "review"):
                require(
                    modules[kind][key][k] == replaymods[kind][key][k], "复跑统计改变"
                )
    print(
        "TC05-012 PASS | 3706 paired predictions checked against independent run, same manifest and labels. Scores within 0.0001.",
        flush=True,
    )
    for tag, paths in [("models", MODELS), ("code", CODES)]:
        require(
            baseline[tag] == replay[tag] == {k: digest(k) for k in paths},
            "代码版本或参数已变化 " + tag,
        )
    require(
        digest(CODES[0])
        == "ff2b396d575313945230bbaeb15784d53049e0ce6409abc996dfc392dcc8a422",
        "旧代码未对应工单04",
    )
    require(
        cfg["parent"] == load(ROOT / "models/fusion.json")["version"]
        and cfg["parent"] != cfg["version"],
        "校准版本关联错误",
    )
    for key, v in [("before", cfg["parent"]), ("after", cfg["version"])]:
        require(modules["audio"][key]["version"] == v + " · ONNX", "模型名称与记录不符")
    print(
        f"TC05-013 PASS | {cfg['parent']} -> {cfg['version']}, QC05-v1 {MANIFEST[:12]}, code {digest(CODES[1])[:12]}, calibration {digest(MODELS[3])[:12]}.",
        flush=True,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--rerun", type=Path)
    again = p.parse_args().rerun
    if again is None:
        (ROOT / "runtime").mkdir(exist_ok=True)
        again = Path(tempfile.mkdtemp(prefix="verify-", dir=ROOT / "runtime"))
        subprocess.run(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                str(EVAL / "run.py"),
                "--out",
                str(again),
            ],
            cwd=ROOT,
            check=True,
        )
    verify(again)
