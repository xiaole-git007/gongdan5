"""在本机预置演示任务后执行。只读复核与任务；--rerun 触发实际复跑。"""
from pathlib import Path
from playwright.sync_api import sync_playwright
import argparse
import os

args = argparse.ArgumentParser()
args.add_argument("--rerun",action="store_true")
args.add_argument("--out",type=Path,default=Path("runtime/browser"))
opts = args.parse_args()
opts.out.mkdir(exist_ok=True, parents=True)
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="msedge", headless=True)
    p = browser.new_page(viewport={"width":1440, "height":1000}, locale="zh-CN")
    p.set_default_timeout(15000)
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    p.on("response", lambda r: errors.append(str(r.status)+" "+r.url) if r.status >= 400 else None)
    def shot(name):
        p.evaluate("window.scrollTo(0,0)")
        p.screenshot(path=opts.out / (name+".jpg"), quality=92)
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"), name
        print("PASS",name,flush=True)
    def goto(name):
        p.locator(f'nav [data-screen="{name}"]').click()
        p.locator("#"+name).wait_for(state="visible")
    p.goto(os.getenv("BASE","http://127.0.0.1:8500/"))
    p.locator("#auth button").click()
    p.locator("#serviceList .service-item").first.wait_for()
    assert p.locator("#serviceList .service-item").count() == 6
    p.locator('[data-log="inferences"]').click()
    p.locator("#records table").wait_for()
    shot("monitor")
    p.locator('[data-log="exceptions"]').click()
    p.locator('[data-log="requests"]').click()
    goto("badcases")
    p.locator('#bcList [data-case="BC-005"]').click()
    p.wait_for_function('document.querySelector("#bcEvidence audio")?.duration===10')
    assert "0.3837" in p.locator("#bcEvidence").inner_text()
    assert p.locator("#bcReviewForm").is_visible()
    shot("badcase")
    p.locator('#bcCategories [data-category="视觉检测"]').click()
    p.locator('#bcList [data-case="BC-009"]').click()
    p.wait_for_function('document.querySelector("#bcEvidence img")?.naturalWidth>0')
    p.locator("#bcZoom").click()
    p.locator("#large .close").click()
    goto("evaluation")
    p.locator('#changedSamples [data-bcid="BC-005"]').wait_for()
    assert "41.18%" in p.locator("#evalContent").inner_text()
    shot("evaluation")
    if opts.rerun:
        with p.expect_response(lambda r:r.url.endswith("/api/evaluation/run") and r.request.method=="POST") as response:
            p.locator("#evalRun").click()
        assert response.value.status==202
        p.wait_for_function("document.querySelector('#evalStatus').textContent.includes('复跑完成') || document.querySelector('#evalStatus').textContent.includes('复跑失败')",timeout=1200000)
        status = p.locator("#evalStatus").inner_text()
        print(status, flush=True)
        assert "复跑完成" in status
    p.locator('#changedSamples [data-bcid="BC-005"]').click()
    p.wait_for_function('document.querySelector("#bcEvidence audio")?.duration===10')
    goto("desk")
    p.locator("#collectBadcase").wait_for()
    p.wait_for_function('document.querySelector("#detail audio")?.duration>0 && Array.from(document.querySelectorAll("#detail img")).every(x=>x.naturalWidth)')
    shot("desk")
    p.locator("#collectBadcase").click()
    p.locator("#bcDialog").wait_for(state="visible")
    assert p.locator("#bcForm select[name=task_id]").input_value().startswith("IQ-")
    p.locator("#bcForm .close").click()
    p.locator("#fill").click()
    assert p.locator("#review").is_visible()
    p.locator("#review .close").click()
    with p.expect_download() as dl:
        p.locator(".hero a").click()
    assert "质量检验报告" in Path(dl.value.path()).read_text("utf8")
    goto("products")
    p.locator('[data-code="DEMO-CAST"]').click()
    p.locator("#demo").click()
    p.wait_for_function('document.querySelector("[name=audio]").files.length===1')
    p.locator("#job .close").click()
    p.set_viewport_size({"width":390,"height":844})
    for name in ("monitor","badcases","evaluation","desk","products"):
        goto(name)
        p.wait_for_timeout(350)
        shot("mobile-"+name)
    assert not errors, errors
    print("PASS 样本预览、评测跳转、创建与复核弹窗、HTML 报告下载、五页移动端宽度，无脚本或 HTTP 错误")
    browser.close()
