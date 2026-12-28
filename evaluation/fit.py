"""将 03-2 已冻结的验证集预测校准为补偿参数。此脚本只读取验证分数及既有模型配置。"""

from pathlib import Path
import hashlib, json
import numpy as np
from freeze import EVAL, ROOT, csvrows, dump


def calibrate():
    p = EVAL / "calibration/validation.csv"
    data = csvrows(p)
    if (
        len(data) != 802
        or len({r["sample"] for r in data}) != 802
        or any(r["device"] != "id_04" or r["label"] not in ("0", "1") for r in data)
    ):
        raise ValueError("只允许 03-2 的 id_04 完整验证集")
    normal = [float(r["standard"]) for r in data if r["label"] == "0"]
    if len(normal) != 702 or not np.all(
        (np.array(normal) >= 0) & (np.array(normal) <= 1)
    ):
        raise ValueError("验证集异常")
    base = json.loads((ROOT / "models/fusion.json").read_text("utf8"))
    q = 0.995
    return dict(
        version="audio_v3.1",
        parent=base["version"],
        device="id_04",
        validation_sha256=hashlib.sha256(
            p.read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest(),
        n=len(data),
        normal=len(normal),
        quantile=q,
        secondary_cutoff=float(np.quantile(normal, q)),
        compensation_weight=1 - base["config"]["plain_weight"],
        base_threshold=base["threshold"],
    )


if __name__ == "__main__":
    model = calibrate()
    dump(ROOT / "models/audio_v31.json", model)
    print(json.dumps(model, indent=2))
