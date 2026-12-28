"""工单 05-02。原始推理快照与人工复核分表保存，公开标签不计入人工复核。"""

from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Literal, Optional, get_args
from uuid import uuid4
import json
import re

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .store import engine, query

router = APIRouter(prefix="/api/badcases", tags=["Badcase"])
SEEDS = Path(__file__).resolve().parents[1] / "badcases"
Category = Literal[
    "视觉检测", "异常检测", "精密测量", "音频检测", "多模态融合", "Agent诊断"
]
Status = Literal["待复核", "已复核"]


def now():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def evidence_file(item):
    name = item["sample_id"]
    if not re.fullmatch(r"D0[34]_\d{5}", name):
        raise ValueError("无效样本编号")
    suffix = ".wav" if name.startswith("D04") else ".jpg"
    return SEEDS / "media" / (name + suffix)


def initialize():
    """SQLite 和 PostgreSQL 共用。启动时只补新记录，不覆盖历史版本。"""
    rows = json.loads((SEEDS / "cases.json").read_text(encoding="utf8"))
    with engine.begin() as db:
        db.execute(
            text(
                """
            CREATE TABLE IF NOT EXISTS badcases (
                id varchar(36) PRIMARY KEY,
                task_id varchar(36) REFERENCES tasks(id),
                created varchar(36) NOT NULL,
                category varchar(16) NOT NULL,
                payload text NOT NULL
            )"""
            )
        )
        db.execute(
            text(
                """
            CREATE TABLE IF NOT EXISTS badcase_reviews (
                case_id varchar(36) REFERENCES badcases(id) NOT NULL,
                revision integer NOT NULL,
                stamp varchar(36) NOT NULL,
                payload text NOT NULL,
                PRIMARY KEY(case_id,revision)
            )"""
            )
        )
        for case in rows:
            cid = case.pop("id")
            category = case.pop("category")
            assert category in get_args(Category)
            if sha256(evidence_file(case).read_bytes()).hexdigest() != case["sha256"]:
                raise ValueError(f"{cid} 媒体校验失败")
            db.execute(
                text(
                    """
                INSERT INTO badcases (id,created,category,payload)
                VALUES (:id,:created,:category,:payload)
                ON CONFLICT (id) DO NOTHING
            """
                ),
                dict(id=cid, created=now(), category=category, payload=encode(case)),
            )
            existing = db.execute(
                text("SELECT payload FROM badcases WHERE id=:id"), {"id": cid}
            ).scalar_one()
            if json.loads(existing)["sha256"] != case["sha256"]:
                raise ValueError(f"{cid} 已关联其他样本，禁止替换")


initialize()


class NewCase(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    task_id: str = Field(pattern=r"^IQ-[A-Za-z0-9_-]{1,33}$")
    category: Category
    issue: str = Field(min_length=1, max_length=120)
    cause: str = Field(min_length=1, max_length=600)
    suggestion: str = Field(default="", max_length=600)


class Revision(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    reviewer: str = Field(min_length=1, max_length=60)
    defect: str = Field(min_length=1, max_length=120)
    anomaly: Literal["正常", "异常", "待定"]
    conclusion: str = Field(min_length=1, max_length=600)
    revision: int = Field(ge=0)


def snapshot(category, task):
    """只接受已存档的服务输出，不采信前端传入的分数、标签或模型版本。"""
    mode = {
        "音频检测": "audio",
        "多模态融合": "fusion",
        "Agent诊断": "agent",
        "精密测量": "measure",
    }.get(category, "visual")
    model = task[mode]
    version = model.get("version")
    if mode == "measure":
        version = "03-1 平面标定测量" if task["gauge"] else "录入值（无测量模型）"
        prediction = (
            f"{model['value']:.4f} mm，公差区间 [{model['lo']}, {model['hi']}] mm"
        )
    elif mode == "agent":
        prediction = model["observation"] + " · " + model["advice"]
    elif mode == "fusion":
        prediction = model["status"] + " · " + model["rule"]
    elif mode == "audio":
        prediction = model["status"]
        if model.get("reasons"):
            prediction += " · " + "、".join(model["reasons"])
        if model.get("review_policy"):
            version += " · " + model["review_policy"]
    else:
        labels = sorted({box["label"] for box in model.get("boxes", [])})
        prediction = " · ".join([model["status"], *labels])
    return dict(
        prediction=prediction,
        version=version,
        confidence=model.get("confidence"),
        score=model.get("score"),
        threshold=model.get("threshold"),
        reference=None,
        source=f"质检任务 {task['name']} · {task['batch']}",
        hashes=task["hashes"],
    )


def rows(cid=None):
    sql = """
        SELECT b.id, b.task_id, b.created, b.category, b.payload,
               r.revision, r.stamp, r.payload AS result
        FROM badcases b LEFT JOIN badcase_reviews r ON b.id=r.case_id
    """
    params = {}
    if cid is not None:
        sql += " WHERE b.id=:id"
        params["id"] = cid
    sql += """ ORDER BY CASE WHEN b.task_id IS NULL THEN 1 ELSE 0 END,
               CASE WHEN b.task_id IS NOT NULL THEN b.created END DESC,
               b.id, r.revision DESC"""
    records = {}
    for r in query(sql, **params):
        key = r["id"]
        if key not in records:
            case = json.loads(r["payload"])
            uid = r["task_id"]
            if uid:
                url = f"/api/tasks/{uid}/files/"
                gauge = r["category"] == "精密测量" and "gauge" in case["hashes"]
                case.update(
                    image=url + ("gauge" if gauge else "image"), audio=url + "audio"
                )
            else:
                url = f"/api/badcases/{key}/media"
                is_audio = case["sample_id"].startswith("D04")
                case.update(
                    image=None if is_audio else url, audio=url if is_audio else None
                )
            records[key] = dict(
                **case,
                id=key,
                task_id=uid,
                category=r["category"],
                created=r["created"],
                reviews=[],
                review=None,
                revision=0,
                status="待复核",
            )
        if r["revision"] is not None:
            case = records[key]
            review = dict(
                **json.loads(r["result"]), stamp=r["stamp"], revision=r["revision"]
            )
            if not case["reviews"]:
                case.update(review=review, revision=r["revision"], status="已复核")
            case["reviews"].append(review)
    return list(records.values())


@router.get("")
def cases(category: Optional[Category] = None, status: Optional[Status] = None):
    all_rows = rows()
    counts = dict.fromkeys(get_args(Category), 0)
    items, reviewed = [], 0
    for c in all_rows:
        counts[c["category"]] += 1
        reviewed += int(c["review"] is not None)
        if (not category or category == c["category"]) and (
            not status or status == c["status"]
        ):
            items.append(c)
    return dict(
        items=items,
        categories=list(counts),
        counts=counts,
        total=len(all_rows),
        reviewed=reviewed,
    )


@router.get("/{cid}")
def detail(cid: str):
    records = rows(cid)
    if not records:
        raise HTTPException(404, "Badcase 不存在")
    return records[0]


@router.get("/{cid}/media")
def media(cid: str):
    case = detail(cid)
    if case["task_id"]:
        raise HTTPException(404, "请查看关联质检任务的媒体")
    try:
        content = evidence_file(case).read_bytes()
    except FileNotFoundError:
        raise HTTPException(404, "样本文件不存在")
    if sha256(content).hexdigest() != case["sha256"]:
        raise HTTPException(409, "样本摘要与登记不一致")
    return Response(content, media_type="audio/wav" if case["audio"] else "image/jpeg")


@router.post("", status_code=201)
def create(data: NewCase, req: Request):
    req.state.task = data.task_id
    tasks = query("SELECT payload,state FROM tasks WHERE id=:id", id=data.task_id)
    if not tasks:
        raise HTTPException(404, "质检任务不存在")
    if tasks[0]["state"] != "已完成":
        raise HTTPException(409, "仅能收集已完成的质检任务")
    source = json.loads(tasks[0]["payload"])
    record = snapshot(data.category, source)
    record.update(data.model_dump(exclude={"task_id", "category"}))
    cid = "BC-" + uuid4().hex[:12].upper()
    query(
        """INSERT INTO badcases (id,task_id,created,category,payload)
             VALUES (:id,:uid,:created,:category,:payload)""",
        id=cid,
        uid=data.task_id,
        created=now(),
        category=data.category,
        payload=encode(record),
    )
    return detail(cid)


@router.post("/{cid}/review")
def append_review(cid: str, rev: Revision, req: Request):
    case = detail(cid)
    req.state.task = case["task_id"] or ""
    if case["revision"] != rev.revision:
        raise HTTPException(409, "复核版本已更新，请刷新后再提交")
    try:
        query(
            """INSERT INTO badcase_reviews (case_id,revision,stamp,payload)
                 VALUES (:id,:r,:stamp,:payload)""",
            id=cid,
            r=rev.revision + 1,
            stamp=now(),
            payload=encode(rev.model_dump(exclude={"revision"})),
        )
    except IntegrityError as exc:
        # 两名操作者读到同一版时由 (case_id,revision) 主键防止互相覆盖。
        raise HTTPException(409, "复核版本已更新，请刷新后再提交") from exc
    return detail(cid)
