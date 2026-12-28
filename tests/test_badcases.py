"""TC05-005 至 008，独立临时库。在项目根执行 python -X utf8 tests/test_badcases.py。"""

import json
import logging
import os
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
API = "/api/badcases"
UID = "IQ-BC05DEMO"


def isolated_run():
    """以子进程首次加载应用，避免复用其他测试或开发环境的数据库/会话。"""
    with TemporaryDirectory(prefix="bc05-", dir=ROOT / "tests") as td:
        env = os.environ.copy()
        for key in [
            "DATABASE_URL",
            "MINIO",
            "REDIS",
            "QC_PASSWORD",
            "HTTPS",
            "PYTHONOPTIMIZE",
        ]:
            env.pop(key, None)
        env["QC_RUNTIME"] = td
        subprocess.run(
            [sys.executable, "-X", "utf8", __file__, "--isolated"],
            cwd=ROOT,
            env=env,
            check=True,
        )


def fixtures(store, cases):
    """组合两条真实错判，仅为接口存储夹具，不开展跨模态质量评价。"""

    def record(row):
        return dict(
            status=row["prediction"],
            confidence=row["confidence"],
            version=row["version"],
            score=row["score"],
            threshold=row["threshold"],
        )

    a, v = cases["BC-005"], cases["BC-009"]
    hashes = {}
    for key, item, ext in [("image", v, ".jpg"), ("audio", a, ".wav")]:
        raw = (ROOT / "badcases/media" / (item["sample_id"] + ext)).read_bytes()
        store.put(f"{UID}/{key}", raw)
        hashes[key] = sha256(raw).hexdigest()
    old = dict(
        name="仅供接口测试",
        kind="cast",
        batch="FIXTURE",
        audio=record(a),
        visual=record(v),
        hashes=hashes,
        gauge=False,
        measure=dict(value=20.0, lo=19.9, hi=20.1),
        fusion=dict(status="REVIEW", rule="测试规则", version="fixture"),
        agent=dict(observation="测试观察", advice="测试建议", version="fixture"),
    )
    store.query("INSERT INTO products VALUES ('TEST','仅供接口测试','FIXTURE','cast')")
    for uid, state in [(UID, "已完成"), (UID + "F", "失败")]:
        store.query(
            "INSERT INTO tasks VALUES(:uid,'TEST',:created,:state,:data)",
            uid=uid,
            created=a["created"],
            state=state,
            data=json.dumps(old),
        )


def run():
    logging.disable(logging.WARNING)
    sys.path.insert(0, str(ROOT))
    from backend import store, badcases
    from backend.app import app

    assert Path(store.engine.url.database).parent == Path(os.environ["QC_RUNTIME"])
    assert not store.s3 and not store.cache
    try:
        with TestClient(app) as client:
            assert client.get(API).status_code == 401
            client.post("/api/login", data=dict(account="inspector")).raise_for_status()
            data = client.get(API).raise_for_status().json()
            rows = {r["id"]: r for r in data["items"]}
            assert data["total"] == len(rows) >= 10
            assert data["reviewed"] == 0 and all(
                r["reference"] and not r["review"] for r in rows.values()
            )
            fixtures(store, rows)
            payload = dict(
                task_id=UID,
                category="音频检测",
                issue="测试漏报",
                cause="夹具复现 BC-005 临界漏报",
                suggestion="检查分支补偿",
            )
            created = {}
            for category in data["categories"]:
                form = dict(payload, category=category)
                res = client.post(API, json=form)
                assert res.status_code == 201, res.text
                created[category] = res.json()
                assert client.get(API + "/" + res.json()["id"]).json() == res.json()
            assert len(created) == 6
            case = created["音频检测"]
            assert (
                case["score"] == rows["BC-005"]["score"]
                and case["prediction"] == "正常"
            )
            assert case["reference"] is None and case["revision"] == 0
            for key in ["image", "audio"]:
                raw = client.get(case[key]).raise_for_status().content
                assert sha256(raw).hexdigest() == case["hashes"][key]
            for modified, error in [
                ({"task_id": UID + "F"}, 409),
                ({"score": 0.99}, 422),
                ({"task_id": UID + "X"}, 404),
                ({"category": "无效分类"}, 422),
                ({"cause": " "}, 422),
            ]:
                assert (
                    client.post(API, json=dict(payload, **modified)).status_code
                    == error
                )
            print(
                f"TC05-005 PASS | {UID} 临时库，六类创建各 201，BC-005 推理快照及图音摘要一致，失败任务 409，非法参数 422"
            )
            for cat in data["categories"]:
                result = (
                    client.get(API, params=dict(category=cat, status="待复核"))
                    .raise_for_status()
                    .json()
                )
                assert (
                    len(result["items"])
                    == result["counts"][cat]
                    == 1 + data["counts"][cat]
                )
                assert all(r["category"] == cat for r in result["items"])
            assert client.get(API, params=dict(category="无效分类")).status_code == 422
            print(
                "TC05-006 PASS | 六类筛选与统计一致，含临时记录的音频 9、视觉 5，其他各 1"
            )
            target = API + "/BC-005"
            rev = dict(
                reviewer="自动化模拟复核",
                defect="异常待定",
                anomaly="待定",
                conclusion="模拟流程，需复听",
                revision=0,
            )
            assert (
                client.post(
                    target + "/review", json=dict(rev, reviewer=" ")
                ).status_code
                == 422
            )
            initial = (
                client.post(target + "/review", json=rev).raise_for_status().json()
            )
            assert initial["review"]["anomaly"] == "待定"
            assert client.post(target + "/review", json=rev).status_code == 409
            rev.update(
                revision=1,
                defect="音频漏报",
                anomaly="异常",
                conclusion="模拟复核，公开标签为异常，需复测",
            )
            updated = (
                client.post(target + "/review", json=rev).raise_for_status().json()
            )
            store.engine.dispose()
            badcases.initialize()
            reloaded = client.get(target).raise_for_status().json()
            assert reloaded == updated
            assert reloaded["reference"] == "异常" and reloaded["prediction"] == "正常"
            assert [r["revision"] for r in reloaded["reviews"]] == [2, 1]
            assert all(reloaded["review"][k] == rev[k] for k in rev if k != "revision")
            filtered = client.get(API, params=dict(status="已复核")).json()
            assert filtered["items"] == [reloaded] and filtered["reviewed"] == 1
            assert filtered["total"] == data["total"] + 6
            print(
                "TC05-007 PASS | BC-005 模拟复核两版，旧版重提 409，重连及重新初始化后两版保留，原预测和公开标签未变"
            )
            before = json.loads(
                (ROOT / "evaluation/results/before.json").read_text("utf8")
            )
            wrong = {r["id"]: r for r in before if r["label"] != r["pred"]}
            assert len(set(r["sample_id"] for r in rows.values())) == len(rows)
            for r in rows.values():
                original = wrong[r["sample_id"]]
                assert r["prediction"] != r["reference"]
                assert abs(r["score"] - original["score"]) < 1e-4
                assert r["cause"] and r["suggestion"] and r["issue"]
                media = client.get(r["image"] or r["audio"]).raise_for_status()
                assert media.headers["content-type"].startswith(
                    "audio/" if r["audio"] else "image/"
                )
                assert (
                    sha256(media.content).hexdigest()
                    == r["sha256"]
                    == original["sha256"]
                )
            report = (ROOT / "badcases/问题分析报告.md").read_text("utf8")
            assert all(k in report for k in rows)
            print(
                f"TC05-008 PASS | {len(rows)} 条逐案分析均命中基线错判，媒体摘要、原因、建议及报告编号齐全"
            )
    finally:
        store.engine.dispose()


def test_badcases():
    isolated_run()


if __name__ == "__main__":
    if sys.argv[1:] == ["--isolated"]:
        run()
    else:
        isolated_run()
