"""使用工单05运行中的服务，补测 PCB、公开卡片、融合及诊断。不参与主试验拟合。"""
import argparse
import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import statistics
import sys
import os

import cv2
import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
from services.measurement.geometry import measure

client = httpx.Client(trust_env=False, timeout=240)
manifest_file = Path("checks/manifest.json")
manifest = json.loads(manifest_file.read_text("utf8"))
classes = ["open", "short", "mousebite", "spur", "copper", "pin-hole"]


def media(x):
    raw = (Path("checks/media") / x["file"]).read_bytes()
    if sha256(raw).hexdigest() != x["sha256"]:
        raise ValueError(x["file"])
    return raw


def infer(port, **payload):
    r = client.post(f"http://127.0.0.1:{port}/infer", json=payload)
    r.raise_for_status()
    result = r.json()
    assert result["inspection_id"] == payload["inspection_id"]
    return result


def overlap(a, b):
    area = lambda r: max(0, r[2] - r[0]) * max(0, r[3] - r[1])
    inter = area([max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])])
    return inter / (area(a) + area(b) - inter)


def score_pcb(pred, gt):
    details = []
    tp = fp = fn = 0
    for k, label in enumerate(classes, 1):
        boxes = {f: [b[:4] for b in row if b[4] == k] for f, row in gt.items()}
        n = sum(map(len, boxes.values()))
        ranked = sorted(((b["confidence"], f, b["bbox"]) for f, row in pred.items()
                         for b in row if b["label"] == label), key=lambda p: -p[0])
        hits = []
        for _, f, b in ranked:
            best, i = max(((overlap(b, ref), i) for i, ref in enumerate(boxes[f])), default=(0, None))
            if best >= 0.5:
                boxes[f].pop(i)
            hits.append(int(best >= 0.5))
        matched = sum(hits)
        precision = np.cumsum(hits) / np.arange(1, len(hits) + 1)
        recall = np.cumsum(hits) / n
        ap = np.mean([precision[recall >= cut].max(initial=0.) for cut in np.arange(101)/100])
        details.append(dict(label=label, tp=matched, fp=len(hits)-matched, fn=n-matched, ap50=float(ap)))
        tp += matched
        fp += len(hits)-matched
        fn += n-matched
    return dict(tp=tp, fp=fp, fn=fn, precision=tp/max(1,tp+fp), recall=tp/(tp+fn),
                f1=2*tp/(2*tp+fp+fn), map50=statistics.mean(x["ap50"] for x in details), classes=details)


def pcb():
    preds, gt = {}, {}
    for x in manifest["pcb"]:
        f = x["file"]
        gt[f] = x["boxes"]
        r = infer(8501, inspection_id=f, kind="pcb", measure={},
                  image=base64.b64encode(media(x)).decode())
        assert r["threshold"] == 0.25 and r["version"] == "pcb_strict · 640"
        preds[f] = r["boxes"]
    return {"predictions": preds, "result": score_pcb(preds, gt)}


def cards():
    c = json.loads(Path("models/public_camera.json").read_text("utf8"))
    result = []
    for row in manifest["cards"]:
        img = cv2.imdecode(np.frombuffer(media(row), np.uint8), 1)
        if img.shape[1] > img.shape[0]:
            img = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
        ref = row["reference"]
        x, _ = measure(img, c, "length", row["roi"], True, ref, ref-0.1, ref+0.1)
        result.append(dict(file=row["file"], **x))
    return result


def rules():
    # 人工构造规则单测。期望值单独列出，不能解释为同一产品的分类真值。
    # 视觉异常，音频异常，视觉置信，音频置信，尺寸，复测，拒识，规则，判定
    specs = [
        (0,0,.9,.9,20.2,0,0,"R1","NG"), (1,1,.8,.9,19.8,0,0,"R1","NG"),
        (1,1,.8,.9,20.0,0,0,"R2","NG"), (1,1,.6,.2,20.0,0,0,"R2","NG"),
        (1,0,.8,.8,20.0,0,0,"R3","NG"), (1,0,.6,.9,20.1,0,0,"R3","NG"),
        (0,1,.9,.9,20.0,0,0,"R4","REVIEW"), (0,0,.2,.9,20.0,0,0,"R4","REVIEW"),
        (0,0,.8,None,20.0,0,1,"R4","REVIEW"), (0,0,.7,.6,20.0,1,0,"R4","REVIEW"),
        (1,0,.5,.8,20.0,0,0,"R4","REVIEW"), (1,1,.5,.9,20.0,0,0,"R4","REVIEW"),
        (0,0,.8,.9,20.0,0,0,"R5","OK"), (0,0,.6,.6,19.9,0,0,"R5","OK"),
        (0,0,.8,.9,20.1,0,0,"R5","OK"),
    ]
    result = []
    for i,(bad,loud,v,a,value,review,guard,rule,status) in enumerate(specs):
        uid = f"SIM-05-{i+1:02}"
        x = dict(inspection_id=uid, visual=dict(inspection_id=uid,status="NG" if bad else "OK",confidence=v),
                 audio=dict(inspection_id=uid,status="异常" if loud else "正常",confidence=a,
                            reasons=["拒识"] if guard else []),
                 measure=dict(value=value,lo=19.9,hi=20.1,manual_review=bool(review)))
        y = infer(8503, **x)
        discord = bad != loud
        ok = (y["status"] == status and y["rule"].startswith(rule) and y["review_required"]
              and ("视觉与音频结论冲突" in y["reasons"]) == discord)
        result.append(dict(inputs=x, expected=[rule,status], real=y, conflict=discord, passed=ok))
    return result


def diagnose(fusion):
    kb = {x["id"]:x for x in json.loads(Path("models/records.json").read_text("utf8"))}
    out = []
    for idx,kind,phrase in [(0,"cast","复核标定和公差"),(4,"pcb","隔离样件并复查检测区域")]:
        raw = Path("samples",kind+".jpg").read_bytes()
        sim = fusion[idx]
        data = dict(**sim["inputs"], fusion=sim["real"], kind=kind, image=base64.b64encode(raw).decode())
        result = infer(8504, **data)
        refs = result.pop("sources")
        ids = [z["id"] for z in refs]
        out.append(dict(test=sim["inputs"]["inspection_id"],kind=kind,sha256=sha256(raw).hexdigest(),
                        expected=phrase, observed=result, refs=ids, hit="F-36" in ids,
                        traceable=bool(refs) and all(z == kb.get(z["id"]) and z["location"] for z in refs),
                        advice_ok=phrase in result["advice"] and "禁止生产放行" in result["advice"]))
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("runtime/aux"))
    output = parser.parse_args().out
    output.mkdir(parents=True, exist_ok=True)
    def save(name, data):
        (output / (name+".json")).write_bytes((json.dumps(data, ensure_ascii=False, indent=1)+"\n").encode())
        print(name, "已保存", flush=True)
        return data
    cards_data = save("cards", cards())
    f = save("rules", rules())
    a = save("diagnosis", diagnose(f))
    p = save("pcb", pcb())["result"]
    conflicts = [x for x in f if x["conflict"]]
    metrics = []
    def add(name, metric, value, n, note):
        metrics.append(dict(name=name,metric=metric,value=value,n=n,note=note))
    add("PCB 检测", "精确率 / 召回率 / F1", " / ".join(f"{p[k]:.2%}" for k in ("precision","recall","f1")),
        len(manifest["pcb"]), f"DeepPCB 分组留出，单视角 640，置信度 ≥ 0.25，IoU ≥ 0.50。TP {p['tp']}，FP {p['fp']}，FN {p['fn']}。")
    add("PCB 检测", "截断 mAP@0.50", f"{p['map50']:.2%}",len(manifest["pcb"]),
        "仅积分线上接口实际返回的框。六类分别按 101 点插值，不与低分全量 AP 混用。")
    mae = statistics.mean(x["absolute_error_mm"] for x in cards_data)
    mre = statistics.mean(x["relative_error_pct"] for x in cards_data)
    num = sum(x["status"]=="OK" for x in cards_data)
    add("公开卡片", "平均绝对偏差 / 相对偏差", f"{mae:.3f} mm / {mre:.2f}%",len(cards_data),
        f"按尺寸表 85.60 ± 0.10 mm，{num}/{len(cards_data)} 在区间。仅作功能核查，缺少可溯源标准件，不能验收计量精度。")
    add("融合规则", "规则与结论一致", f"{sum(x['passed'] for x in f)}/{len(f)}",len(f),
        f"合成单测覆盖 R1 至 R5。其中 {sum(x['passed'] for x in conflicts)}/{len(conflicts)} 条冲突正确处置。")
    add("智能诊断", "检索命中 / 建议符合 / 引用完整",
        " / ".join(f"{sum(x[k] for x in a)}/{len(a)}" for k in ("hit","advice_ok","traceable")),len(a),
        "模拟超差和视觉拦截，核对 F-36、预期处置短语与原始条文。未评估真实根因。")
    save("summary",dict(dataset=manifest["version"], sha256=sha256(manifest_file.read_bytes()).hexdigest(),
                        generated=datetime.now(timezone.utc).isoformat(), metrics=metrics))
    print(json.dumps(metrics,ensure_ascii=False))


if __name__ == "__main__":
    main()
