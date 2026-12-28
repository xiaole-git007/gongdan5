import os, runpy, time, threading, base64
from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse

role = os.environ["ROLE"]
app = FastAPI(title=role)
impl = runpy.run_path("services/" + role + "/main.py")
if role == "audio-service":
    # Ingestion-only: keep the frozen D04 scorer and the test-only index unchanged.
    from pathlib import Path
    extra = set(Path("models/d05_training.sha256").read_text("ascii").splitlines())
    if len(extra) != 6018 or extra.intersection(impl["domains"]):
        raise RuntimeError("D05 数据指纹版本不匹配")
    impl["domains"].update(extra)
lock = threading.Lock()
calls = errors = seconds = 0


@app.get("/health")
def health():
    return dict(
        service=role, edition="QC05", pid=os.getpid(),
        device=impl.get("device", "cpu"),
        ready=impl.get("ready", lambda: True)(),
    )


@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    return f"inspections_total {calls}\ninspection_errors_total {errors}\ninference_seconds_total {seconds}\n"


@app.post("/infer")
def infer(x: dict):
    global calls, errors, seconds
    start = time.perf_counter()
    with lock:
        calls += 1
        try:
            r = impl["predict"](x)
            return dict(
                **r,
                inspection_id=x["inspection_id"],
                ms=round((time.perf_counter() - start) * 1000, 1),
            )
        except (ValueError, KeyError) as e:
            errors += 1
            raise HTTPException(422, str(e)[:120])
        except Exception:
            errors += 1
            raise
        finally:
            seconds += time.perf_counter() - start
