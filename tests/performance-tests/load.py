import httpx, time, os, json, threading, math, statistics, base64
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

base = os.getenv("BASE", "http://127.0.0.1:8500")
c = httpx.Client(base_url=base + "/api/", trust_env=False, timeout=200)
c.post(
    "login", data=dict(account="inspector", secret=os.getenv("QC_PASSWORD", ""))
).raise_for_status()


def data(n):
    return Path("samples/" + n).read_bytes()


files = {
    "image": ("cast.jpg", data("cast.jpg")),
    "audio": ("pump.wav", data("pump.wav")),
}
out = {}


def run(k, func):
    barrier = threading.Barrier(10)

    def call(i):
        barrier.wait()
        t = time.perf_counter()
        try:
            r = func(i).raise_for_status().json()
            return [
                round((time.perf_counter() - t) * 1000, 2),
                r["inspection_id"],
                r.get("score"),
            ]
        except Exception as ex:
            return [None, str(ex)[:100]]

    start = time.perf_counter()
    with ThreadPoolExecutor(10) as pool:
        rows = list(pool.map(call, range(10)))
    dt = time.perf_counter() - start
    times = sorted(r[0] for r in rows if r[0] != None)
    out[k] = dict(
        count=len(times),
        errors=10 - len(times),
        seconds=dt,
        rps=len(times) / dt,
        p95_ms=times[-1] if times else None,
        rows=rows,
    )
    print(k, len(times), dt, flush=True)


def save():
    Path("docs/load.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False), "utf8"
    )


if not os.getenv("BASE"):
    for port, name in [(8501, "visual"), (8502, "audio")]:
        run(
            name,
            lambda i: c.post(
                f"http://127.0.0.1:{port}/infer",
                json=dict(
                    inspection_id="PERF-" + str(i),
                    kind="cast",
                    measure={},
                    image=base64.b64encode(data("cast.jpg")).decode(),
                    audio=base64.b64encode(data("pump.wav")).decode(),
                ),
            ),
        )
        save()
code = "BENCH-" + str(int(time.time()))
c.post(
    "products", json=dict(code=code, name="叶轮并发验证", batch="PERF-10", kind="cast")
).raise_for_status()
t0 = time.perf_counter()
run(
    "submit",
    lambda i: c.post(
        "tasks", data=dict(product=code, value=20, lo=19.9, hi=20.1), files=files
    ),
)
save()
ids = [r[1] for r in out["submit"]["rows"] if r[0] != None]
out["samples"] = []
while time.perf_counter() - t0 < 520:
    tasks = [t for t in c.get("tasks").json() if t["id"] in ids]
    out["samples"].append(
        [round(time.perf_counter() - t0, 1), c.get("status").json()["gpu"]]
    )
    if all(r["state"] in ["已完成", "失败"] for r in tasks):
        break
    time.sleep(1)
out["wall"] = time.perf_counter() - t0
out["results"] = [
    dict(
        id=r["id"],
        state=r["state"],
        elapsed=r["elapsed"],
        trace=c.get("tasks/" + r["id"]).json()["trace"],
    )
    for r in tasks
]
save()
print("done", out["wall"])
