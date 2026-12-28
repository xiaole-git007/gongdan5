from pathlib import Path
from base64 import b64encode
import httpx, json

c = httpx.Client(trust_env=False, timeout=90)
rows = []
for uid in ["D04_04029", "D04_03101", "D04_04028", "D04_03068", "D04_03076", "D05_00000"]:
    wav = c.get("http://127.0.0.1:8326/api/audio/" + uid).raise_for_status().content
    old = (
        c.post("http://127.0.0.1:8326/api/detect", files={"file": ("pump.wav", wav)})
        .raise_for_status()
        .json()["prediction"]
    )
    new = (
        c.post(
            "http://127.0.0.1:8502/infer",
            json=dict(inspection_id=uid, audio=b64encode(wav).decode()),
        )
        .raise_for_status()
        .json()
    )
    if uid == "D05_00000":
        assert "D05 外域复核" in new["reasons"]
    diff = abs(old["anomaly_score"] - new["base_score"])
    rows.append(
        dict(
            uid=uid,
            original=old["anomaly_score"],
            onnx=new["base_score"],
            delta=diff,
            old_review=old["manual_review"],
            new_review=bool(new["reasons"]),
        )
    )
    print(rows[-1])
    assert diff < 0.001 and old["manual_review"] == bool([r for r in new["reasons"] if "补判" not in r])
Path("docs/parity.json").write_text(json.dumps(rows, indent=2))
