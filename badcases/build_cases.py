"""以固定的公开评测记录生成复核队列和分类统计。输入只来自基线逐样本记录。"""

import csv
import json
import shutil
from collections import Counter
from pathlib import Path
from hashlib import sha256

OUT = Path(__file__).resolve().parent
ROOT = OUT.parent
# 固定编号，依次覆盖强分歧、弱响应、未触发护栏、误报、铸件低响应与边界误判。
EXAMPLES = {
    "D04_03067": (
        "两分支分歧",
        "普通分支只占低分区，标准化分支的高分经四分之一加权后未能越过总阈值。",
        "用独立验证设备校准标准化分支补判线，同时跟踪新增误报。",
    ),
    "D04_03068": (
        "弱异常",
        "标准化分支有中等响应，普通分支接近零。原始二分类漏报，弱异常规则已要求复核。",
        "同工况复听，对复核区间单独统计召回与工作量。",
    ),
    "D04_03069": (
        "两分支弱响应",
        "两条分支得分都很低，原复核策略也未触发。这类漏报无法只靠分支高分补判挽回。",
        "抽查低分正常档，收集同工况新标签，在独立数据上验证分段检测。",
    ),
    "D04_03070": (
        "复核条件未满足",
        "综合分低于弱异常区下限 0.12，且标准化分支未到 0.55，原复核策略未触发。",
        "评估扩大抽检范围的成本，按设备跟踪未送审漏报。",
    ),
    "D04_03092": (
        "临界漏报",
        "标准化分支接近满分，综合分仍略低于阈值，原策略因模型分歧送审。",
        "比较补判和全局下调阈值两种方案的误报成本。",
    ),
    "D04_03139": (
        "低分箱漏报",
        "原策略未触发。低分箱置信来自其他设备的验证统计，在本设备上仍会漏报。",
        "分设备评估低分区间的漏报，保留低分抽检和复听样本。",
    ),
    "D04_03182": (
        "临界误报",
        "标准化分支偏高使综合分略过阈值，验证分箱支持不足，原策略已要求复核。",
        "用近阈值的正常音频做回归，避免仅追求召回。",
    ),
    "D04_03181": (
        "正常样本高响应",
        "标准化分支高响应，普通分支也给出较高分。基线将正常录音判为异常。",
        "核实转速与负载，增加相同工况下的正常对照，保留人工复听。",
    ),
    "D03_00443": (
        "小区域与整图判定",
        "左上环面可见局部暗点，整图异常分接近零。全局平均池化可能削弱局部特征，暗点与缺陷的关系需标注确认。",
        "由质检员定位疑点并核对标签，在独立图像上比较局部裁切与整图判定。",
    ),
    "D03_00122": (
        "低分漏检",
        "外缘明暗不均，整图分类仍给出较低异常分。数据仅有图级标签，无法由此定位漏检区域。",
        "对照同批次的光照与旋转位置，补充区域标注，再验证归一化。",
    ),
    "D03_00671": (
        "临界误检",
        "公开标签为正常，得分只略高于当前铸件阈值。该阈值下 NG 的分类置信偏低。",
        "将边界样本纳入复测，校准阈值时同时追踪漏检增量。",
    ),
    "D03_00682": (
        "非临界误检",
        "原图左下外缘与背景灰度接近。得分明显高于阈值，单纯小幅调整临界区很难纠正。背景影响仍待验证。",
        "在独立验证集对比背景遮罩前后的异常分，保留难负例。",
    ),
}


def describe(r):
    if r["kind"] == "audio":
        return "音频检测", "异常声音漏报" if r["label"] else "正常声音误报"
    return "视觉检测", "铸件缺陷漏检" if r["label"] else "正常铸件误检"


def build():
    before = json.loads((ROOT / "evaluation/results/before.json").read_text("utf8"))
    wrong = {r["id"]: r for r in before if r["pred"] != r["label"]}
    media = OUT / "media"
    media.mkdir(exist_ok=True)
    cases = []
    for index, (uid, (reason, cause, action)) in enumerate(EXAMPLES.items(), 1):
        r = wrong[uid]
        category, issue = describe(r)
        src = ROOT / r["path"]
        if sha256(src.read_bytes()).hexdigest() != r["sha256"]:
            raise ValueError("媒体摘要错误 " + uid)
        shutil.copyfile(src, media / src.name)
        audio = r["kind"] == "audio"
        names = ["正常", "异常"] if audio else ["OK", "NG"]
        secondary = r.get("secondary")
        if audio:
            plain = (r["score"] - 0.25 * secondary) / 0.75
            cause = f"普通分支 {plain:.4f}，标准化分支 {secondary:.4f}。" + cause
        else:
            plain = None
        cases.append(
            dict(
                id=f"BC-{index:03}",
                sample_id=uid,
                category=category,
                issue=issue + " · " + reason,
                cause=cause,
                suggestion=action,
                source=f"公开样本 · {uid} · "
                + ("水泵 id_06" if audio else "铸件 test"),
                original=r["source"],
                sha256=r["sha256"],
                prediction=names[r["pred"]],
                reference=names[r["label"]],
                version=r["version"] + (" · guard-2" if audio else ""),
                confidence=r["confidence"],
                score=r["score"],
                threshold=r["threshold"],
                reasons=r["reasons"],
                plain=plain,
                secondary=secondary,
            )
        )
    (OUT / "cases.json").write_bytes(
        (json.dumps(cases, ensure_ascii=False, indent=2) + "\n").encode("utf8")
    )
    counts = Counter(describe(r) for r in wrong.values())
    selected = Counter(describe(wrong[uid]) for uid in EXAMPLES)
    with (OUT / "分类统计.csv").open("w", encoding="utf-8-sig", newline="") as fp:
        w = csv.writer(fp, lineterminator="\n")
        w.writerow(["类别", "问题", "基线错判数", "选入复核队列数"])
        for key, n in sorted(counts.items()):
            w.writerow([*key, n, selected[key]])
        w.writerow(["合计", "", len(wrong), len(cases)])
    print(f"评测记录 {len(before)}，基线错判 {len(wrong)}，导入 {len(cases)}")
    return cases


if __name__ == "__main__":
    build()
