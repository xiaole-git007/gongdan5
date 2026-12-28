import os, io, json, secrets, time
from pathlib import Path
from sqlalchemy import create_engine, text

root = Path(os.getenv("QC_RUNTIME", "runtime"))
root.mkdir(parents=True, exist_ok=True)
engine = create_engine(
    os.getenv("DATABASE_URL", f"sqlite:///{root.as_posix()}/quality.sqlite"), pool_pre_ping=True
)
with engine.begin() as c:
    for sql in Path("database/init.sql").read_text().split(";"):
        if sql.strip():
            c.execute(text(sql))


def query(sql, **params):
    with engine.begin() as c:
        r = c.execute(text(sql), params)
        return [dict(x) for x in r.mappings()] if r.returns_rows else []


def one(sql, **kw):
    a = query(sql, **kw)
    if not a:
        raise KeyError()
    return a[0]


bucket = "inspection"
s3 = cache = None
if os.getenv("MINIO"):
    from minio import Minio

    s3 = Minio(
        os.environ["MINIO"],
        access_key=os.environ["MINIO_ROOT_USER"],
        secret_key=os.environ["MINIO_ROOT_PASSWORD"],
        secure=False,
    )
    if not s3.bucket_exists(bucket):
        s3.make_bucket(bucket)
if os.getenv("REDIS"):
    from redis import Redis

    cache = Redis.from_url(os.environ["REDIS"], decode_responses=True)
sessions = {}


def token(name):
    key = secrets.token_urlsafe(32)
    if cache:
        cache.setex(key, 28800, name)
    else:
        sessions[key] = (name, time.time() + 28800)
    return key


def user(key):
    if cache:
        return cache.get(key)
    name, exp = sessions.get(key, (None, 0))
    return name if time.time() < exp else None


def revoke(key):
    if cache:
        cache.delete(key)
    else:
        sessions.pop(key, None)


def put(key, data):
    if s3:
        s3.put_object(bucket, key, io.BytesIO(data), len(data))
    else:
        p = root / key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)


def get(key):
    if s3:
        r = s3.get_object(bucket, key)
        try:
            return r.read()
        finally:
            r.close()
            r.release_conn()
    return (root / key).read_bytes()
