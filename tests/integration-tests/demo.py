import httpx, time, os
from pathlib import Path

c = httpx.Client(
    base_url=os.getenv("BASE", "http://127.0.0.1:8500") + "/api/",
    timeout=60,
    trust_env=False,
)
c.post(
    "login", data={"account": "inspector", "secret": os.getenv("QC_PASSWORD", "")}
).raise_for_status()
for k, n in [("pcb", "PCB 控制板"), ("cast", "泵体叶轮")]:
    code = "DEMO-" + k.upper()
    r = c.post("products", json=dict(code=code, name=n, kind=k, batch="DEMO-05"))
    assert r.status_code in (200, 409), r.text
    files = dict(
        image=(k + ".jpg", Path("samples/" + k + ".jpg").read_bytes()),
        audio=("pump.wav", Path("samples/pump.wav").read_bytes()),
    )
    r = c.post(
        "tasks", data=dict(product=code, value=20, lo=19.9, hi=20.1), files=files
    )
    print(r.status_code, r.text, flush=True)
    uid = r.json()["inspection_id"]
    for _ in range(360):
        t = c.get("tasks/" + uid).json()
        if t["state"] in ("已完成", "失败"):
            break
        time.sleep(1)
    print(
        t["state"],
        t.get("error"),
        t.get("visual"),
        t.get("audio"),
        t["trace"],
        flush=True,
    )
