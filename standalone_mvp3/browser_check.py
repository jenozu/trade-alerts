import subprocess, sys, tempfile, time, urllib.request
from playwright.sync_api import sync_playwright

with tempfile.TemporaryDirectory() as directory, sync_playwright() as p:
    browser = p.chromium.launch()
    for mode, port in (("journal",8766),("analytics",8767)):
        proc = subprocess.Popen([sys.executable,"-m","standalone_mvp3."+mode,"--data-dir",directory+"/"+mode,"--demo"])
        url = f"http://127.0.0.1:{port}"
        try:
            for _ in range(100):
                try:
                    urllib.request.urlopen(url+"/api/health",timeout=1).close()
                    break
                except OSError:
                    time.sleep(.2)
            page = browser.new_page()
            errors=[]
            page.on("pageerror",lambda e: errors.append(str(e)))
            page.goto(url)
            if mode=="journal":
                page.locator("#create-form button").click()
                page.locator("#trade-table tbody tr").wait_for()
                page.locator('[data-tab="replay"]').click()
                page.locator("#replay-start").click()
                page.locator("#replay-meta").get_by_text("Cursor",exact=False).wait_for()
            else:
                page.locator("#csv").fill("side,timestamp,price,quantity,contract,commission,fees\nbuy,2026-12-10T14:30:00Z,20000,1,MNQZ26,1,0\nsell,2026-12-10T14:31:00Z,20010,1,MNQZ26,1,0")
                page.locator("#import").click()
                page.get_by_text("Imported 2 fills").wait_for()
                assert "18.00" in page.locator("#analytics-stats").inner_text()
            assert not errors, errors
            print(mode,"browser launch and interaction passed",flush=True)
            page.close()
        finally:
            proc.terminate()
            proc.wait(timeout=10)
    browser.close()
