import base64, json, io, numpy as np, onnxruntime as ort
from pathlib import Path
from scipy.io import wavfile
from scipy.signal import resample_poly
from services.dsp import mel

opt = ort.SessionOptions()
opt.intra_op_num_threads = 2
net = ort.InferenceSession("models/pump.onnx", opt, providers=["CPUExecutionProvider"])
cfg = json.loads(Path("models/fusion.json").read_text())
t = cfg["threshold"]
correction = json.loads(Path("models/audio_v31.json").read_text("utf8"))
if cfg["version"] != correction["parent"] or t != correction["base_threshold"]:
    raise ValueError("音频校准器和基础模型不匹配")


def compensate(base, standard):
    # Only the tail above the validation normal quantile receives an extra vote.
    excess = max(0.0, standard - correction["secondary_cutoff"])
    return min(1.0, base + correction["compensation_weight"] * excess)


domains = set(Path("models/d05.sha256").read_text().splitlines())


def predict(d):
    rate, x = wavfile.read(io.BytesIO(base64.b64decode(d["audio"])))
    if not 4000 <= rate <= 192000 or not 0 < len(x) <= rate * 120:
        raise ValueError("音频须在 120 秒以内")
    duration = len(x) / rate
    if x.ndim == 2:
        x = x[:, 0]
    if x.dtype == np.uint8:
        x = (x.astype("f") - 128) / 128
    elif x.dtype.kind == "i":
        x = x.astype("f") / float(2 ** (8 * x.itemsize - 1))
    if not np.isfinite(x).all() or abs(x).max() > 2:
        raise ValueError("无效音频")
    if rate != 16000:
        g = int(np.gcd(rate, 16000))
        x = resample_poly(x, 16000 // g, rate // g)
    import hashlib

    pcm = np.clip(np.rint(x * 32768), -32768, 32767).astype("<i2")
    external = hashlib.sha256(pcm.tobytes()).hexdigest() in domains
    scores = []
    corrected = []
    standard = []
    why = {"D05 外域复核"} if external else set()
    width = np.exp(np.arange(64) * np.log(1 + 8000 / 700) / 65)
    for i in range(0, len(x), 160000):
        y = x[i : i + 160000]
        m = mel(np.pad(y, (0, 160000 - len(y))))[:, :496]
        a, b = [float(v.item()) for v in net.run(None, {"mel": m[None]})]
        score = 0.75 * a + 0.25 * b
        scores.append(score)
        standard.append(b)
        corrected.append(compensate(score, b))
        power = np.exp(m).mean(-1) / width
        if np.quantile(power, 0.1) / np.average(power, weights=width) >= 0.4:
            why.add("强噪声")
        if len(y) < 32000:
            why.add("时长不足")
        if np.sqrt(np.mean(y * y)) < 1e-5:
            why.add("静音")
        if np.mean(abs(y) >= 0.999) >= 0.01:
            why.add("削波")
        if score < t and b >= 0.761128306388855:
            why.add("模型分歧")
        if not why and 0.12 <= score < t and b >= 0.55:
            why.add("弱异常复核区")
        if not why and 0.20 <= score < 0.70:
            why.add("边界分数复核区")
    if len(scores) > 1:
        why.add("多段音频")
    s = max(scores)
    r = cfg["bins"].get(f"{int(s >= t)}_{min(4, int(s * 5))}", dict(n=0, correct=0))
    c = (r["correct"] + 1) / (r["n"] + 2)
    if r["n"] < 20 or c < 0.5:
        why.add("验证支持不足")
    # Preserve guard-2 and its confidence bins; a changed decision always needs review.
    new_score = max(corrected)
    if s < t <= new_score:
        why.add("标准化分支补判，需复听")
    return dict(
        base_score=s,
        secondary=standard[corrected.index(new_score)],
        review_policy="guard-2",
        version=correction["version"] + " · ONNX",
        score=new_score,
        threshold=t,
        status="异常" if new_score >= t else "正常",
        confidence=None if why else c,
        reasons=sorted(why),
        duration=duration,
        rate=rate,
    )
