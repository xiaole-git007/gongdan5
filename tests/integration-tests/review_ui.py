"""只在一次性数据库中测试浏览器保存和刷新，不代替本人复核。"""
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
os.chdir(ROOT)
root_temp = ROOT / "runtime"
root_temp.mkdir(exist_ok=True)
py = os.environ.get("QC_TEST_PYTHON", r"D:\jieshiqi\envs\yolo\python.exe")
if not Path(py).is_file():
    py = sys.executable

with TemporaryDirectory(prefix="review-", dir=root_temp) as tmp:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    env = dict(os.environ, QC_RUNTIME=tmp)
    for name in ["DATABASE_URL","MINIO","REDIS","QC_PASSWORD","HTTPS"]:
        env.pop(name,None)
    url = "http://127.0.0.1:"+str(port)
    proc = subprocess.Popen(
        [py, "-X", "utf8", "-m", "uvicorn", "backend.app:app", "--host", "127.0.0.1", "--port",str(port)],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    try:
        with httpx.Client(trust_env=False) as client:
            for _ in range(40):
                if proc.poll() is not None:
                    raise RuntimeError("隔离服务未启动")
                try:
                    assert client.get(url+"/health").json()["pid"] == proc.pid
                    break
                except httpx.ConnectError:
                    time.sleep(.25)
            else:
                raise TimeoutError()
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="msedge",headless=True)
            p = b.new_page(viewport={"width":1440,"height":1080})
            p.set_default_timeout(12000)
            p.goto(url)
            p.locator("#auth button").click()
            def select():
                p.locator('nav [data-screen="badcases"]').click()
                p.locator('#bcList [data-case="BC-005"]').click()
                p.wait_for_function('document.querySelector("#bcEvidence audio")?.duration===10')
            select()
            form = p.locator("#bcReviewForm")
            form.locator("[name=reviewer]").fill("自动化测试 · 隔离库")
            form.locator("[name=defect]").fill("模拟录入 · 水泵异常声")
            form.locator("[name=anomaly]").select_option(label="异常")
            form.locator("[name=conclusion]").fill("表单保存回归，仅模拟输入。无人工核签效力。")
            with p.expect_response(lambda r: r.url.endswith("/BC-005/review")) as action:
                form.locator("button").click()
            assert action.value.status==200 and action.value.json()["revision"]==1
            p.reload()
            select()
            p.locator("#bcReview .review-history").wait_for()
            assert "自动化测试 · 隔离库" in p.locator("#bcReview .review-history").inner_text()
            assert form.locator("[name=anomaly]").input_value()=="异常"
            assert "已复核 1" in p.locator("#bcSummary").inner_text()
            p.screenshot(path=root_temp/"review-demo.jpg",quality=90)
            print("PASS 仅用临时库。BC-005 通过浏览器提交，返回 200、第 1 版。重载后历史、结论、状态及已复核数均保留。")
            b.close()
    finally:
        proc.terminate()
        proc.wait(timeout=15)
