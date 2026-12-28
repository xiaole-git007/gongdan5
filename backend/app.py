from typing import Optional
from .pipeline import *
from . import monitor, regression
from .badcases import router as badcase_router
import asyncio, contextlib
from fastapi import FastAPI, HTTPException, Request, Response, UploadFile, Form
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.exc import IntegrityError
from typing import Literal
from PIL import Image
import uuid, wave, subprocess, mimetypes, hmac

app = FastAPI(title="工单05 · 工业产品智能质检")
password = os.getenv("QC_PASSWORD")
if os.getenv("DATABASE_URL") and not password:
    raise SystemExit("请设置 QC_PASSWORD")
accounts = {"inspector": password or ""}
if password:
    for role in ("admin", "reviewer"):
        value = os.getenv(role.upper() + "_PASSWORD")
        if value:
            accounts[role] = value
    if len(set(accounts.values())) != len(accounts):
        raise SystemExit("请为每个角色分别配置口令")
    if os.getenv("DATABASE_URL") and len(accounts) != 3:
        raise SystemExit("内网模式需同时配置三类账号")

for row in query("select id from tasks where state not in ('已完成','失败')"):
    workers.submit(process, row["id"])


@app.middleware("http")
async def auth(req: Request, next_call):
    if req.url.path.startswith("/api/") and req.url.path not in (
        "/api/login",
        "/api/mode",
    ):
        req.state.account = user(req.cookies.get("qc05", ""))
        if not req.state.account:
            return JSONResponse({"detail": "请登录"}, 401)
        if password and req.method == "POST" and req.url.path != "/api/logout":
            expected = "reviewer" if req.url.path.rstrip("/").endswith("/review") else "inspector"
            if req.state.account not in (expected, "admin"):
                return JSONResponse({"detail": "当前角色没有此操作权限"}, 403)
    r = await next_call(req)
    if req.url.path.startswith("/api/"):
        r.headers["cache-control"] = "no-store"
    return r


@app.exception_handler(KeyError)
@app.exception_handler(FileNotFoundError)
async def missing(req, e):
    return JSONResponse({"detail": "记录不存在"}, 404)


@app.exception_handler(IntegrityError)
async def duplicate(req, e):
    return JSONResponse({"detail": "编号已存在或复核版本已更新"}, 409)


@app.get("/health")
def health():
    return dict(ready=bool(query("select 1")), service="backend", edition="QC05", pid=os.getpid())


@app.get("/api/mode")
def mode(req: Request):
    return dict(local=not password, authenticated=bool(user(req.cookies.get("qc05", ""))))


@app.post("/api/login")
def login(response: Response, account: str = Form(...), secret: str = Form("")):
    if account not in accounts or not hmac.compare_digest(
        secret.encode(), accounts[account].encode()
    ):
        raise HTTPException(401, "账户或口令错误")
    response.set_cookie(
        "qc05",
        token(account),
        httponly=True,
        samesite="strict",
        max_age=28800,
        secure=os.getenv("HTTPS") == "1",
    )
    return dict(account=account)


@app.get("/api/me")
def me(req: Request):
    a = req.state.account
    return dict(account=a, role=a if password else "demo", can_review=not password or a in ("reviewer", "admin"),
                can_submit=a in ("inspector", "admin"))


@app.get("/api/admin/summary")
def admin_summary(req: Request):
    if req.state.account != "admin":
        raise HTTPException(403, "仅管理员可查看")
    return dict(roles=sorted(accounts), products=one("select count(*) n from products")["n"],
                tasks=one("select count(*) n from tasks")["n"],
                reviews=one("select count(*) n from reviews")["n"])


@app.post("/api/logout")
def logout(req: Request, response: Response):
    revoke(req.cookies["qc05"])
    response.delete_cookie("qc05")
    return {"ok": True}


class Product(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    code: str = Field(pattern="^[A-Za-z0-9_-]{1,48}$")
    name: str = Field(min_length=1, max_length=80)
    batch: str = Field(min_length=1, max_length=60)
    kind: Literal["cast", "pcb"]


@app.post("/api/products")
def create(p: Product):
    query("insert into products values (:code,:name,:batch,:kind)", **p.model_dump())
    return p


@app.get("/api/products")
def products():
    return query("select * from products order by code")


@app.get("/api/tasks")
def tasks():
    rows = query(
        "select t.*, (select count(*) from reviews r where r.task=t.id) as revisions from tasks t order by created desc"
    )
    for r in rows:
        x = json.loads(r.pop("payload"))
        r.update(
            name=x["name"],
            kind=x["kind"],
            batch=x["batch"],
            level=x.get("fusion", {}).get("status"),
            elapsed=x.get("elapsed"),
        )
    return rows


@app.get("/api/sample/{name}")
def sample(name: str):
    if name not in ("cast.jpg", "pcb.jpg", "gauge.jpg", "pump.wav"):
        raise KeyError
    return Response(
        Path("samples", name).read_bytes(), media_type=mimetypes.guess_type(name)[0]
    )


@app.post("/api/tasks", status_code=202)
def submit(
    req: Request,
    product: str = Form(...),
    image: UploadFile = ...,
    audio: UploadFile = ...,
    value: float = Form(...),
    lo: float = Form(...),
    hi: float = Form(...),
    gauge: Optional[UploadFile] = None,
):
    p = one("select * from products where code=:c", c=product)
    if not (0 < value < 1e6 and 0 <= lo < hi < 1e6):
        raise HTTPException(422, "尺寸或公差不合法")
    uid = "IQ-" + uuid.uuid4().hex[:14].upper()
    files = {}
    for key, f in [("image", image), ("audio", audio), ("gauge", gauge)]:
        if not f:
            continue
        raw = f.file.read(16 * 1024 * 1024 + 1)
        if len(raw) > 16 * 1024 * 1024:
            raise HTTPException(413, "单文件最大 16 MiB")
        try:
            if key == "audio":
                with wave.open(io.BytesIO(raw)) as w:
                    if (
                        not 0 < w.getnframes() <= 120 * w.getframerate()
                        or not 4000 <= w.getframerate() <= 192000
                        or not 1 <= w.getnchannels() <= 2
                        or len(w.readframes(w.getnframes()))
                        != w.getnframes() * w.getsampwidth() * w.getnchannels()
                    ):
                        raise ValueError
            else:
                with Image.open(io.BytesIO(raw)) as im:
                    if (
                        im.format not in ("JPEG", "PNG")
                        or im.width * im.height > 16000000
                    ):
                        raise ValueError
                    im.verify()
        except Exception:
            raise HTTPException(
                422,
                (
                    "请上传有效 PCM WAV（最长 120 秒）"
                    if key == "audio"
                    else "请上传有效 JPEG 或 PNG（最多 1600 万像素）"
                ),
            )
        files[key] = raw
    for k, b in files.items():
        put(uid + "/" + k, b)
    payload = dict(
        **p,
        hashes={k: hashlib.sha256(b).hexdigest() for k, b in files.items()},
        measure=dict(value=value, lo=lo, hi=hi, source="录入值 · 教学"),
        gauge=bool(gauge),
        trace=[],
    )
    query(
        "insert into tasks values(:i,:p,:t,:s,:d)",
        i=uid,
        p=product,
        t=now(),
        s="排队中",
        d=json.dumps(payload),
    )
    req.state.task = uid
    workers.submit(process, uid)
    return dict(inspection_id=uid)


@app.get("/api/tasks/{uid}")
def detail(uid: str):
    return task(uid)


@app.post("/api/tasks/{uid}/retry")
def retry(uid: str):
    with lock:
        if task(uid)["state"] != "失败":
            raise HTTPException(409, "仅失败任务可重试")
        query("update tasks set state='排队中' where id=:u", u=uid)
        workers.submit(process, uid)
    return dict(inspection_id=uid)


class Review(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reviewer: str = Field(min_length=1, max_length=60)
    opinion: str = Field(min_length=3, max_length=900)
    action: Literal["复测", "维持拦截", "教学判定一致", "进一步核验"]
    revision: int = Field(ge=0)


@app.post("/api/tasks/{uid}/review")
def review(uid: str, r: Review):
    with lock:
        t = task(uid)
        if t["state"] != "已完成" or len(t["reviews"]) != r.revision:
            raise HTTPException(409, "请刷新后复核")
        query(
            "insert into reviews values(:i,:r,:n,:o,:a,:s)",
            i=uid,
            r=r.revision + 1,
            n=r.reviewer,
            o=r.opinion,
            a=r.action,
            s=now(),
        )
        render(uid)
    return task(uid)


@app.get("/api/tasks/{uid}/files/{key}")
def files(uid: str, key: Literal["image", "audio", "heat", "gauge", "view", "report"]):
    t = task(uid)
    if key == "report":
        if t["state"] != "已完成":
            raise HTTPException(409, "报告尚未生成")
        with lock:
            body = render(uid)
        return Response(
            body,
            media_type="text/html",
            headers={"Content-Disposition": f'attachment; filename="{uid}.html"'},
        )
    raw = get(uid + "/" + key)
    return Response(
        raw,
        media_type=(
            "audio/wav"
            if key == "audio"
            else "image/png" if raw.startswith(b"\x89PNG") else "image/jpeg"
        ),
    )


probe_lock = Lock()
previous = {}


def probe(item):
    role, url = item
    try:
        if role == "backend":
            data = dict(ready=health()["ready"], device="FastAPI")
        elif role == "frontend":
            if url:
                ok = "<html" in client.get(url, timeout=4).raise_for_status().text.lower()
            else:
                ok = all(Path("frontend", f).is_file() for f in ("index.html", "app.js", "style.css"))
            data = dict(ready=ok, device="Nginx" if url else "静态资源")
        else:
            data = client.get(url + "/health", timeout=5).raise_for_status().json()
            if data.get("service") != role:
                raise ValueError("服务标识不符")
    except Exception as ex:
        data = dict(ready=False, device="—", detail=type(ex).__name__)
    data["service"] = role
    if not data.get("ready"):
        data.setdefault("detail", "服务依赖未就绪")
    with probe_lock:
        if not data.get("ready") and previous.get(role, True):
            monitor.event("health", role, code=503, error="健康检查失败 · " + data["detail"])
        previous[role] = bool(data.get("ready"))
    return data


# 探针与推理分开调度，拥塞时仍能读取状态。
probes = ThreadPoolExecutor(6)


def services():
    targets = [("frontend", os.getenv("FRONTEND_URL")), ("backend", None), *urls.items()]
    return list(probes.map(probe, targets))


async def heartbeat():
    while True:
        await asyncio.sleep(60)
        await asyncio.get_running_loop().run_in_executor(None, services)


@app.on_event("startup")
async def start_monitor():
    app.state.heartbeat = asyncio.create_task(heartbeat())


@app.on_event("shutdown")
async def stop_monitor():
    app.state.heartbeat.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await app.state.heartbeat


def gpu():
    try:
        a = (
            subprocess.check_output(
                [
                    "nvidia-smi",
                    "--query-gpu=name,memory.used,memory.total,utilization.gpu",
                    "--format=csv,noheader,nounits",
                ],
                timeout=4,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            .decode()
            .splitlines()[0]
            .split(", ")
        )
        return dict(name=a[0], used=int(a[1]), total=int(a[2]), util=int(a[3]))
    except Exception:
        return None


@app.get("/api/status")
def status():
    return dict(
        services=services(),
        gpu=gpu(),
        storage="PostgreSQL / MinIO" if s3 else "SQLite / 本地文件",
        mode="内网容器" if password and s3 else "本机验证",
    )


@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    g = gpu()
    return (
        "qc_tasks "
        + str(len(tasks()))
        + "\n"
        + (f"gpu_used_mib {g['used']}\ngpu_utilization {g['util']}\n" if g else "")
    )


app.include_router(badcase_router)
app.middleware("http")(monitor.observe)
app.get("/api/monitor")(monitor.dashboard)
app.include_router(regression.router)

app.mount("/", StaticFiles(directory="frontend", html=True))
