"""教学配对。用演示图和 BC-005 的公开录音验证新版音频补判，保留测试任务。"""
from pathlib import Path
from playwright.sync_api import sync_playwright

out=Path("runtime/browser-submit")
out.mkdir(exist_ok=True,parents=True)
with sync_playwright() as pw:
    b = pw.chromium.launch(channel="msedge")
    p = b.new_page(viewport={"width": 1440, "height": 1000})
    p.set_default_timeout(200000)
    p.on("pageerror", lambda e: print(e, flush=True))
    p.goto("http://127.0.0.1:8500/")
    p.locator("#auth button").click()
    p.locator('nav [data-screen="products"]').click()
    p.locator('[data-code="DEMO-CAST"]').click()
    p.locator("#demo").click()
    p.wait_for_function('document.querySelector("[name=hi]").value==="20.1"')
    p.locator('#submit [name=audio]').set_input_files("badcases/media/D04_03092.wav")
    p.screenshot(path=out/"input.jpg")
    p.locator("#submit .primary").click()
    p.wait_for_selector("#job", state="hidden")
    p.wait_for_selector("#fill")
    p.wait_for_function(
        'document.querySelector(".obs") && document.querySelector("#detail audio").duration>0'
    )
    p.locator("#rail summary").first.click()
    assert "0.4252" in p.locator("#detail").inner_text()
    p.screenshot(path=out/"citations.jpg", full_page=True)
    with p.expect_download() as dl:
        p.locator(".hero a").click()
    dl.value.save_as(out/"example.html")
    print(p.locator(".hero").inner_text())
    b.close()
