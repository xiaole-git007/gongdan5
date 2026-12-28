"""TC05-001 至 004。隔离数据库、临时音频副本，依赖本机工单05模型服务。"""
from pathlib import Path
import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

import httpx
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]


def expect_task(c, uid, state):
    for _ in range(430):
        row = c.get("/api/tasks/" + uid).raise_for_status().json()
        if row["state"] in ("失败", "已完成"):
            assert row["state"] == state, (row["state"], row.get("error"))
            return row
        time.sleep(0.5)
    raise TimeoutError(uid)


def outage_test(urls):
    # 只关闭本用例启动的独立副本。端口先由系统分配，确认 PID 后才执行停止。
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    temp = "http://127.0.0.1:" + str(port)
    child = subprocess.Popen([sys.executable, "-X", "utf8", "-m", "uvicorn", "services.server:app",
                             "--host", "127.0.0.1", "--port", str(port)],
                             env=dict(os.environ, ROLE="audio-service"),
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        with httpx.Client(trust_env=False, timeout=2) as http:
            for _ in range(70):
                if child.poll() is not None:
                    raise RuntimeError("临时音频服务启动失败")
                try:
                    data = http.get(temp + "/health").raise_for_status().json()
                    assert data["ready"] and data["pid"] == child.pid
                    break
                except (httpx.ConnectError, httpx.TimeoutException):
                    time.sleep(.2)
            else:
                raise TimeoutError("音频副本未就绪")
    finally:
        child.terminate()
        child.wait(timeout=10)
    urls["audio-service"] = temp
    return data


def run(folder):
    from backend import app, pipeline, store
    folder.mkdir(exist_ok=True, parents=True)
    def save(name, payload):
        (folder / name).write_bytes((json.dumps(payload, ensure_ascii=False, indent=2)+"\n").encode())
    try:
        with TestClient(app.app) as c:
            assert c.get("/api/monitor").status_code == 401
            c.post("/api/login", data={"account": "inspector"}).raise_for_status()
            assert c.get("/").status_code == 200
            health = c.get("/api/status").raise_for_status().json()
            ok = {x["service"] for x in health["services"] if x["ready"]}
            assert ok == set(pipeline.roles + ["backend","frontend"]), health
            save("services.json", health)
            print("TC05-001 PASS | 监控鉴权、首页可访问，六项就绪", flush=True)
            c.post("/api/products", json=dict(code="SIM05",name="教学叶轮",kind="cast",batch="TC05")).raise_for_status()
            # 未同步的教学输入，验证服务流程及补判逻辑，不计入真实多模态精度。
            picture = Path("samples/cast.jpg").read_bytes()
            sound = Path("badcases/media/D04_03092.wav").read_bytes()
            def submit():
                r = c.post("/api/tasks", data=dict(product="SIM05",value=20,lo=19.9,hi=20.1),
                           files={"image":("cast.jpg",picture),"audio":("D04_03092.wav",sound)})
                assert r.status_code == 202, r.text
                return r.json()["inspection_id"]
            uid = submit()
            done = expect_task(c, uid, "已完成")
            log = store.one("select * from qc_events where task=:i and source='/api/tasks' and method='POST'",i=uid)
            assert log["ms"] >= 0 and log["code"] == 202 and log["stamp"] and done["agent"]["sources"]
            save("task.json", {"id":uid, "state":done["state"], "hashes":done["hashes"],
                               "trace":done["trace"],"post":log,"audio":done["audio"],
                               "fusion":done["fusion"],"observation":done["agent"]["observation"]})
            print(f"TC05-002 PASS | {uid} POST /api/tasks 返回 202，{log['ms']} ms，完成归档", flush=True)
            monitor = c.get("/api/monitor").raise_for_status().json()
            inferred = [x for x in monitor["inferences"] if x["task"] == uid]
            assert {x["service"] for x in inferred} == set(pipeline.roles)
            assert all(x["ms"] >= 0 and x["code"] == 200 and x["version"] and x["output"] for x in inferred)
            a = done["audio"]
            assert a["base_score"] < a["threshold"] <= a["score"] and a["confidence"] is None
            assert "audio_v3.1" in a["version"] and "标准化分支补判，需复听" in a["reasons"]
            print(f"TC05-003 PASS | 四阶段输出、版本及耗时齐全。BC-005 新分 {a['score']:.6f}，保留复核",flush=True)
            original = pipeline.urls["audio-service"]
            stopped = outage_test(pipeline.urls)
            try:
                health = c.get("/api/status").raise_for_status().json()
                assert not next(x for x in health["services"] if x["service"] == "audio-service")["ready"]
                fail_id = submit()
                failed = expect_task(c,fail_id,"失败")
                assert "服务不可用" in failed["error"], failed
                faults = c.get("/api/monitor").json()
                assert any(e["task"] == fail_id and "服务不可用" in e["detail"] for e in faults["exceptions"])
                assert any(e["task"] == fail_id and e["code"] == 503 for e in faults["inferences"])
            finally:
                pipeline.urls["audio-service"] = original
            c.post("/api/tasks/"+fail_id+"/retry").raise_for_status()
            recovered = expect_task(c,fail_id,"已完成")
            assert recovered["attempts"][-1]["error"] == failed["error"]
            # 额外检查超时分类。仅这一项使用模拟传输。
            def timeout(req):
                raise httpx.ReadTimeout("test", request=req)
            real = pipeline.client
            try:
                with httpx.Client(transport=httpx.MockTransport(timeout)) as stub:
                    pipeline.client = stub
                    try:
                        pipeline.call("audio-service",{"inspection_id":"SIM-TIMEOUT"})
                    except RuntimeError as error:
                        assert "超时" in str(error)
            finally:
                pipeline.client = real
            final = c.get("/api/monitor").raise_for_status().json()
            assert any(e["task"] == "SIM-TIMEOUT" and e["code"] == 504 for e in final["inferences"])
            save("monitor.json",final)
            save("recovery.json",dict(task=fail_id,stopped_copy=stopped,error=failed["error"],
                                      retry=recovered["state"],attempts=recovered["attempts"],
                                      status_while_offline=health["services"]))
            print(f"TC05-004 PASS | {fail_id} 停止独立音频副本，记录 503 并原单重试成功。模拟超时另记 504",flush=True)
    finally:
        store.engine.dispose()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=Path("runtime/acceptance"))
    args = p.parse_args()
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    for name in ("DATABASE_URL","QC_PASSWORD","REDIS","MINIO","HTTPS","FRONTEND_URL",
                 "VISUAL_URL","AUDIO_URL","FUSION_URL","DIAGNOSIS_URL"):
        os.environ.pop(name, None)
    (ROOT / "runtime").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "runtime") as tmp:
        os.environ["QC_RUNTIME"] = tmp
        run(args.out.resolve())
