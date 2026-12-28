"""工单 05。只记录结构化运行信息，不保存正文、查询串、文件或登录信息。"""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
import logging
import time
import uuid

from starlette.concurrency import run_in_threadpool
from .store import query, one


def utc():
    return datetime.now(timezone.utc)


def elapsed(start):
    return round((time.perf_counter() - start) * 1000, 2)


def event(kind, source, *, task="", code=200, ms=0, error="", name="",
          version="", output="", method="", stamp=None):
    try:
        query("""insert into qc_events
            (id,stamp,kind,source,task,code,ms,error,name,version,output,method)
            values(:id,:stamp,:kind,:source,:task,:code,:ms,:error,:name,:version,:output,:method)""",
              id=uuid.uuid4().hex, stamp=stamp or utc().isoformat(),
              kind=kind, source=source[:160], task=task[:64], code=code,
              ms=ms, error=error[:240], name=name[:120], version=version[:160],
              output=output[:128], method=method)
    except Exception:
        logging.exception("监控事件未写入 %s %s", kind, source)
    if error:
        logging.warning("QC05 %s %s %s %d %s", kind, source, task, code, error)


async def observe(req, call_next):
    if not req.url.path.startswith("/api/"):
        return await call_next(req)
    start, stamp = time.perf_counter(), utc().isoformat()
    code, error = 500, ""
    try:
        resp = await call_next(req)
        code = resp.status_code
        if code >= 400:
            error = {401: "未登录或会话过期", 404: "记录或接口不存在",
                     409: "编号或修订冲突", 413: "文件超限",
                     422: "输入校验未通过"}.get(code, f"HTTP {code}")
        return resp
    except Exception as exc:
        error = type(exc).__name__
        raise
    finally:
        # 路由模板避免把用户输入、原始路径段或查询参数写入日志。
        path = getattr(req.scope.get("route"), "path", "/api/*")
        uid = getattr(req.state, "task", req.path_params.get("uid", ""))
        await run_in_threadpool(event, "api", path, task=uid, code=code, stamp=stamp,
                                ms=elapsed(start), error=error, method=req.method)


def dashboard():
    since = (utc() - timedelta(hours=24)).isoformat()
    counts = one("""select count(case when kind='api' then 1 end) as calls,
        count(case when error<>'' then 1 end) as errors from qc_events
        where stamp>=:s""", s=since)
    tasks = one("select count(*) as n from tasks where created>=:s", s=since)["n"]
    models = query("""select source as service, name, version, count(*) as count,
        avg(case when code=200 then ms end) as avg_ms,
        max(case when code=200 then ms end) as max_ms,
        count(case when code<>200 then 1 end) as failures from qc_events
        where kind='model' and stamp>=:s group by source,name,version order by source,version""", s=since)
    for model in models:
        for k in ("avg_ms", "max_ms"):
            if model[k] is not None:
                model[k] = round(float(model[k]), 2)
    def recent(fields, predicate):
        return query(f"select stamp,task,{fields} from qc_events where {predicate} "
                     "and stamp>=:s order by stamp desc limit 50", s=since)
    return dict(since=since, **counts, tasks=tasks, models=models,
                requests=recent("method,source as path,code,ms,error", "kind='api'"),
                inferences=recent("source as service,name,version,ms,code,output,error", "kind='model'"),
                exceptions=recent("source,error as detail", "error<>''"))


def evaluation():
    p = Path("evaluation/results/summary.json")
    extra = Path("checks/results/summary.json")
    data = json.loads(p.read_text("utf8")) if p.exists() else {}
    if extra.exists():
        data["supplemental"] = json.loads(extra.read_text("utf8"))["metrics"]
    return data
