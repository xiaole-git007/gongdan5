"""Uses an isolated temporary database and live model services."""

import sys, os, tempfile, shutil, time, sqlite3
from pathlib import Path
from fastapi.testclient import TestClient

root = Path.cwd()
sys.path.insert(0, str(root))
for key in ["DATABASE_URL", "MINIO", "REDIS"]:
    os.environ.pop(key, None)
os.environ["QC_PASSWORD"] = "isolated-test"
os.environ["REVIEWER_PASSWORD"] = "isolated-review"
os.environ["ADMIN_PASSWORD"] = "isolated-admin"
os.environ.pop("HTTPS", None)


def wait(c, path):
    for _ in range(210):
        t = c.get(path).json()
        if t["state"] in ("失败", "已完成"):
            return t
        time.sleep(1)
    raise TimeoutError


with tempfile.TemporaryDirectory() as tmp:
    os.chdir(tmp)
    for name in ["database", "frontend", "samples"]:
        shutil.copytree(root / name, name)
    from backend.app import app, urls, engine

    with TestClient(app) as c:
        assert c.get("/api/tasks").status_code == 401
        assert (
            c.post(
                "/api/login", data=dict(account="inspector", secret="isolated-test")
            ).status_code
            == 200
        )
        print("PASS permission and login")
        prod = dict(code="TEST", name="标定复测", batch="TEST", kind="pcb")
        assert c.post("/api/products", json=prod).status_code == 200
        assert c.post("/api/products", json=prod).status_code == 409
        args = dict(product="TEST", value=20, lo=19.9, hi=20.1)
        files = {
            k: (v, Path("samples", v).read_bytes())
            for k, v in dict(
                image="pcb.jpg", audio="pump.wav", gauge="gauge.jpg"
            ).items()
        }
        for k in ("image", "audio"):
            assert (
                c.post(
                    "/api/tasks", data=args, files={**files, k: ("invalid", b"")}
                ).status_code
                == 422
            )
        print("PASS product, duplicate, image and audio validation")
        endpoint = urls["audio-service"]
        urls["audio-service"] = "http://127.0.0.1:1"
        uid = c.post("/api/tasks", data=args, files=files).json()["inspection_id"]
        path = "/api/tasks/" + uid
        row = wait(c, path)
        assert row["state"] == "失败" and "audio-service" in row["error"]
        print("PASS DEP-08", row["error"])
        urls["audio-service"] = endpoint
        assert c.post(path + "/retry").status_code == 200
        row = wait(c, path)
        assert row["state"] == "已完成", row.get("error")
        assert (
            row["visual"]["boxes"]
            and row["audio"]["score"] < 0.397
            and row["fusion"]["rule"].startswith("R1")
        )
        assert abs(row["measure"]["value"] - 83.677) < 0.03 and row["agent"]["sources"]
        assert all(
            row[k]["inspection_id"] == uid
            for k in ["visual", "audio", "fusion", "agent"]
        )
        print(
            "PASS DEP-03..06 retry",
            uid,
            len(row["visual"]["boxes"]),
            row["measure"]["value"],
            row["agent"]["observation"],
        )
        review = dict(revision=0, reviewer="TEST", opinion="临时库测试", action="复测")
        assert c.get("/api/me").json()["can_review"] is False
        assert c.post(path + "/review", json=review).status_code == 403
        assert c.get("/api/admin/summary").status_code == 403
        assert c.post("/api/logout").is_success
        assert c.post("/api/login", data=dict(account="reviewer", secret="isolated-review")).is_success
        assert c.get("/api/me").json()["can_submit"] is False
        assert c.post("/api/products", json=prod).status_code == 403
        assert c.get("/api/admin/summary").status_code == 403
        assert c.post(path + "/review", json=review).is_success
        assert c.post(path + "/review", json=review).status_code == 409
        assert "临时库测试" in c.get(path + "/files/report").text
        print("PASS revision conflict, report and review")
        assert c.post("/api/logout").is_success and c.get(path).status_code == 401
        assert c.post("/api/login", data=dict(account="admin", secret="isolated-admin")).is_success
        audit = c.get("/api/admin/summary").json()
        assert audit["roles"] == ["admin", "inspector", "reviewer"] and audit["reviews"] == 1
        print("PASS administrator / inspector / reviewer", audit)
        engine.dispose()
    os.chdir(root)
