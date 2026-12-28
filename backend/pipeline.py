from .store import *
from .monitor import event, elapsed
from concurrent.futures import ThreadPoolExecutor
import httpx, base64, traceback, hashlib
from html import escape
from datetime import datetime, timezone
from threading import Lock

workers = ThreadPoolExecutor(3)
parallel = ThreadPoolExecutor(8)
roles = ["visual-service", "audio-service", "fusion-service", "diagnosis-agent"]
urls = {
    r: os.getenv(r.split("-")[0].upper() + "_URL", "http://127.0.0.1:" + str(8501 + i))
    for i, r in enumerate(roles)
}
client = httpx.Client(trust_env=False)
lock = Lock()


def now():
    return datetime.now(timezone.utc).isoformat()


def task(uid):
    row = one("select * from tasks where id=:i", i=uid)
    row.update(json.loads(row.pop("payload")))
    row["reviews"] = query(
        "select * from reviews where task=:i order by revision", i=uid
    )
    return row


def render(uid):
    t = task(uid)
    e = escape

    def img(k):
        return (
            '<img width="300" src="data:image/jpeg;base64,'
            + base64.b64encode(get(uid + "/" + k)).decode()
            + '">'
        )

    v, a, m, f, d = [t[k] for k in ["visual", "audio", "measure", "fusion", "agent"]]
    body = f"""<!doctype html><meta charset=utf-8><title>质检报告 {uid}</title><style>body{{max-width:850px;margin:4% auto;padding:18px;font:16px/1.8 Microsoft YaHei,sans-serif;color:#153149}}h1,h2{{color:#006b66}}section{{border-top:2px solid #16877f;padding:12px;background:#eef7f6}}img{{max-width:47%;vertical-align:middle}}p{{overflow-wrap:anywhere}}</style>
 <small>工业智能质检　/　05　·　教学配对，禁止生产放行</small><h1>质量检验报告　{f['status']}</h1>
 <p>{uid}　{e(t['product'])}　{e(t['name'])}　批次 {e(t['batch'])}　{t['created']}</p>
 <section>{f['rule']}　{' / '.join(f['reasons'])}<br>{d['advice']}</section>
 <h2>检测证据</h2>{img('image')}{img('heat')}
 <p>视觉 {v['status']}　{v['version']}　分值 {v['score']:.5f}　阈值 {v['threshold']:.5f}　置信 {v['confidence']}<br>{e(json.dumps(v['boxes']))}　铸件热图仅表示分类响应</p>
 <p>尺寸 {m['value']:.4f} mm　区间 [{m['lo']}, {m['hi']}]　来源 {m['source']}</p>
 <p>音频 {a['status']}　{a['version']}　异常分 {a['score']:.5f}　阈值 {a['threshold']:.5f}　置信 {a['confidence']}　{'、'.join(a['reasons'])}</p>
 <audio controls src="data:audio/wav;base64,{base64.b64encode(get(uid+'/audio')).decode()}"></audio>
 <h2>诊断与引用</h2>{d['version']} 观察　{e(d['observation'])}　仅供复核。"""
    for z in d["sources"]:
        body += (
            "<p>"
            + e(z["id"] + " · " + z["title"] + " " + z["location"] + "　" + z["text"])
            + "</p>"
        )
    body += "<h2>人工复核</h2>" + ("" if t["reviews"] else "待填写")
    for z in t["reviews"]:
        body += (
            "<p>"
            + e(" · ".join(z[k] for k in ["reviewer", "action", "opinion", "stamp"]))
            + "</p>"
        )
    body += (
        "<h2>过程追溯</h2><p>"
        + e(json.dumps(t["trace"], ensure_ascii=False))
        + "</p><p>"
        + e(str(t["hashes"]))
        + "</p>"
    )
    put(uid + "/report-" + str(len(t["reviews"])), body.encode())
    return body


def call(role, payload):
    start, stamp = time.perf_counter(), now()
    uid = payload["inspection_id"]
    name = {
        roles[0]: "YOLO11n" if payload.get("kind") == "pcb" else "ResNet50",
        roles[1]: "Pump CNN × 2",
        roles[2]: "规则融合",
        roles[3]: "Qwen3-VL + RAG",
    }[role]
    try:
        res = client.post(urls[role] + "/infer", json=payload, timeout=185)
        res.raise_for_status()
        result = res.json()
        if result["inspection_id"] != uid:
            raise ValueError("返回任务不一致")
        version = result["version"]
        if result.get("review_policy"):
            version += " · " + result["review_policy"]
        if result.get("embedding"):
            version += " + " + result["embedding"]
        event("model", role, task=uid, stamp=stamp, name=name, version=version,
              ms=result["ms"], output=result.get("status") or result.get("observation", "完成"))
        return result
    except Exception as ex:
        if isinstance(ex, httpx.TimeoutException):
            code, reason = 504, "模型推理超时"
        elif isinstance(ex, httpx.HTTPStatusError):
            code, reason = ex.response.status_code, "模型返回 HTTP " + str(ex.response.status_code)
        elif isinstance(ex, httpx.TransportError):
            code, reason = 503, "服务不可用"
        else:
            code, reason = 502, "推理响应无效"
        error = reason + " · " + type(ex).__name__
        event("model", role, task=uid, stamp=stamp, name=name, version="未返回",
              ms=elapsed(start), code=code, error=error, output="失败")
        raise RuntimeError(role + " 调用失败 · " + error) from ex


def process(uid):
    start = time.perf_counter()
    data = json.loads(one("select payload from tasks where id=:i", i=uid)["payload"])

    def save(state):
        data["elapsed"] = round(time.perf_counter() - start, 3)
        query(
            "update tasks set state=:s,payload=:p where id=:i",
            i=uid,
            s=state,
            p=json.dumps(data, ensure_ascii=False),
        )

    def read(k):
        b = get(uid + "/" + k)
        if hashlib.sha256(b).hexdigest() != data["hashes"][k]:
            raise ValueError("文件摘要异常")
        return base64.b64encode(b).decode()

    def record(k, obj):
        data[k] = obj
        data["trace"].append(dict(node=k, ms=obj["ms"], time=now()))

    try:
        if data.get("error"):
            data.setdefault("attempts", []).append(
                {"error": data["error"], "trace": data["trace"]}
            )
        for k in ("visual", "audio", "fusion", "agent"):
            data.pop(k, None)
        data["trace"] = []
        data.pop("error", None)
        save("检测中")
        pic = read("image")
        args = dict(inspection_id=uid, kind=data["kind"])
        v = parallel.submit(
            call,
            roles[0],
            dict(
                **args,
                image=pic,
                measure=data["measure"],
                gauge=read("gauge") if data["gauge"] else None,
            ),
        )
        a = parallel.submit(call, roles[1], dict(**args, audio=read("audio")))
        visual = v.result()
        audio = a.result()
        put(uid + "/heat", base64.b64decode(visual.pop("heat")))
        m = visual.pop("measure")
        if "view" in m:
            put(uid + "/view", base64.b64decode(m.pop("view")))
        data["measure"] = m
        record("visual", visual)
        record("audio", audio)
        save("融合中")
        params = dict(**args, visual=visual, audio=audio, measure=m)
        fusion = call(roles[2], params)
        record("fusion", fusion)
        save("诊断中")
        record("agent", call(roles[3], dict(**params, fusion=fusion, image=pic)))
        save("归档中")
        render(uid)
        save("已完成")
    except Exception as e:
        traceback.print_exc()
        data["error"] = (
            str(e)
            if isinstance(e, RuntimeError)
            else "证据或归档异常 · " + type(e).__name__
        )
        if not isinstance(e, RuntimeError):
            event("job", "backend", task=uid, code=500, error=data["error"])
        save("失败")
