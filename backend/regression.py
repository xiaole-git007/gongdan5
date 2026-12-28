"""单机后台评测。仅调用工程内固定脚本，不接受客户端文件路径或命令。"""
from pathlib import Path
from subprocess import DEVNULL, STDOUT, run
from threading import Lock, Thread
import json
import os
import subprocess
import sys
import uuid

from fastapi import APIRouter, HTTPException

from .monitor import event, utc
from .store import root

router = APIRouter(prefix="/api/evaluation", tags=["评测"])
guard = Lock()
job = dict(state="idle", message="可在本机复跑铸件与水泵音频评测。")
latest = root / "evaluation" / "latest.json"
baseline = Path("evaluation/results/summary.json")
script = Path("evaluation/run.py")


def read(p):
    return json.loads(p.read_text("utf8"))


def current():
    if latest.exists() and baseline.exists():
        result = read(latest)
        if result.get("sha256") == read(baseline).get("sha256"):
            return result
    return read(baseline) if baseline.is_file() else {}


@router.get("")
def evaluation():
    data = current()
    extra = Path("checks/results/summary.json")
    if extra.is_file():
        data["supplemental"] = read(extra)["metrics"]
    return data


def enabled():
    return (not os.getenv("DATABASE_URL") and script.is_file() and baseline.is_file()
            and Path("evaluation/media").is_dir())


@router.get("/run")
def status():
    if not enabled():
        return dict(state="unavailable", message="此部署可查看已归档评测。请在具备本地模型和样本的完整工程中复跑。")
    with guard:
        return job.copy()


def execute(folder):
    try:
        folder.mkdir(parents=True)
        with (folder / "run.log").open("wb") as log:
            run([sys.executable, "-X", "utf8", "-u", str(script), "--out", str(folder)],
                stdout=log, stderr=STDOUT, stdin=DEVNULL, timeout=1800, check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                env=dict(os.environ, PYTHONUTF8="1", YOLO_CONFIG_DIR=str(root.resolve())))
        data = read(folder / "summary.json")
        expected = read(baseline)
        if not data.get("modules") or data["sha256"] != expected["sha256"] or data["n"] != expected["n"]:
            raise ValueError("固定测试集版本不匹配")
        tmp = folder / "publish.tmp"
        tmp.write_bytes((folder / "summary.json").read_bytes())
        tmp.replace(latest)
        with guard:
            job.update(state="done", message=f"复跑完成，已核验同一测试集的 {data['n']} 条记录。结果位于 {folder.as_posix()}。")
    except Exception as exc:
        with guard:
            job.update(state="failed", message=f"复跑失败，保留上次结果。请查看 {folder.as_posix()}/run.log。")
        event("job", "evaluation", code=500, error=type(exc).__name__)


@router.post("/run", status_code=202)
def start():
    if not enabled():
        raise HTTPException(409, "当前环境缺少本机复跑条件")
    with guard:
        if job["state"] == "running":
            raise HTTPException(409, "已有评测正在运行")
        name = utc().strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:6]
        job.update(state="running", message="正在校验固定样本并执行新旧版本推理，可切换到其他页面。")
        Thread(target=execute, args=(latest.parent / name,), daemon=True).start()
        return job.copy()
