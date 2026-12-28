"""Restore a local snapshot under a detached archived backend. Does not overwrite live data."""

import os, sys, tempfile, sqlite3, subprocess, shutil, zipfile, io, json
from pathlib import Path

root = Path.cwd()
for k in ("DATABASE_URL", "REDIS", "MINIO", "QC_PASSWORD"):
    os.environ.pop(k, None)
with tempfile.TemporaryDirectory() as d:
    p = Path(d)
    src = sqlite3.connect("file:runtime/quality.sqlite?mode=ro", uri=True)
    snap = sqlite3.connect(p / "backup.sqlite")
    src.backup(snap)
    uid = snap.execute(
        "select id from tasks where state='已完成' order by created limit 1"
    ).fetchone()[0]
    n = snap.execute("select count(*) from tasks").fetchone()[0]
    assert snap.execute("pragma integrity_check").fetchone()[0] == "ok"
    snap.close()
    src.close()
    (p / "runtime").mkdir()
    shutil.copy2(p / "backup.sqlite", p / "runtime/quality.sqlite")
    shutil.copytree(root / "runtime" / uid, p / "runtime" / uid)
    script = """from fastapi.testclient import TestClient
from backend.app import app
with TestClient(app) as c:
 assert c.post('/api/login',data={'account':'inspector'}).is_success
 assert len(c.get('/api/tasks').json())==%d
 assert '质量检验报告' in c.get('/api/tasks/%s/files/report').text
""" % (
        n,
        uid,
    )
    for rev in ("HEAD", "9bb5ea2"):
        with zipfile.ZipFile(
            io.BytesIO(
                subprocess.check_output(
                    [
                        "git",
                        "archive",
                        "--format=zip",
                        rev,
                        "backend",
                        "frontend",
                        "database",
                        *(["badcases"] if rev=="HEAD" else []),
                    ]
                )
            )
        ) as z:
            z.extractall(p)
        subprocess.run([sys.executable, "-X", "utf8", "-c", script], cwd=p, check=True)
        print(
            "PASS isolated restore",
            subprocess.check_output(
                ["git", "rev-parse", "--short", rev], text=True
            ).strip(),
            n,
            uid,
        )
