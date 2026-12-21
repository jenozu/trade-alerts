import socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

SAMPLE = Path(__file__).resolve().parents[1] / "examples/journal_samples/practice_multi_trade.csv"
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None


def start(module, port, directory):
    """module: a standalone_mvp3 name, or a dotted module such as unified.server."""
    name = module if "." in module else "standalone_mvp3." + module
    proc = subprocess.Popen([sys.executable, "-m", name, "--data-dir", directory,
                             "--port", str(port), "--demo"])
    for _ in range(100):
        if proc.poll() is not None:
            raise RuntimeError(module + " exited")
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1).close()
            return proc
        except OSError:
            time.sleep(.2)
    proc.terminate()
    raise RuntimeError(module + " not reachable")


def stop(proc):
    proc.terminate()
    proc.wait(timeout=10)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def shot(page, name):
    if SHOTS:
        SHOTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOTS / (name + ".png")), full_page=True)


def walkthrough(browser, directory, server="app", journal="/", analytics="/analytics"):
    """Import, review, edit, export, replay, analytics, then restart and re-read."""
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    proc = start(server, port, directory)
    page = browser.new_page(viewport={"width": 1366, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        page.goto(url + journal)
        page.locator('[data-tab="files"]').click()
        form = page.locator("#ingest-form")
        form.locator("[name=verified]").check()
        form.locator("[name=synthetic]").check()
        page.locator("#ingest-file").set_input_files(str(SAMPLE))
        page.locator("#ingest-preview").click()
        page.locator("#ingest-status").get_by_text("nothing saved yet", exact=False).wait_for()
        preview = page.locator("#ingest-status").inner_text()
        assert "6 to import" in preview, preview
        page.locator("#ingest-commit").click()
        page.locator("#ingest-status").get_by_text("6 imported", exact=False).wait_for()
        page.locator("#ingest-preview").click()
        page.locator("#ingest-status").get_by_text("6 duplicates skipped", exact=False).wait_for()
        assert page.locator("#ingest-commit").is_disabled()
        with page.expect_download() as download:
            page.locator("#export-csv").click()
        assert download.value.suggested_filename == "journal-practice.csv"
        page.locator("#backup").click()
        page.locator("#backup-status").get_by_text("Verified", exact=False).wait_for()
        shot(page, "01-import-export-backup")
        page.locator('[data-tab="journal"]').click()
        page.locator("#trade-table tbody tr").nth(1).wait_for()
        page.locator("#trade-table tbody tr", has_text="MNQZ26").click()
        page.locator("#detail-fills").get_by_text("partial exit").wait_for()
        page.locator('[data-rule="Honoured the stop"]').select_option("true")
        page.locator("#rules-form button[type=submit]").click()
        page.locator("#detail-history").get_by_text("review", exact=False).wait_for()
        edit = page.locator("#edit-form")
        edit.locator("[name=setup]").fill("sweep_retest")
        edit.locator("[name=reason]").fill("add the setup after review")
        edit.locator("button[type=submit]").click()
        page.locator("#detail-history").get_by_text("add the setup after review", exact=False).wait_for()
        page.locator("#f-setup").select_option("sweep_retest")
        page.locator("#ledger-meta").get_by_text("1 shown", exact=False).wait_for()
        shot(page, "02-trade-review")
        page.locator("#f-clear").click()
        page.locator('[data-tab="replay"]').click()
        page.locator("#replay-commission").fill("0.25")
        page.locator("#replay-fees").fill("0.10")
        page.locator("#replay-start").click()
        page.locator("#replay-meta").get_by_text("Cursor", exact=False).wait_for()
        page.locator('#plan-form [name=size]').fill("1")
        page.locator('#plan-form [name=target]').fill("20010")
        for selector in ("#plan-form button", "#order-form button", '[data-action="step"]',
                         '[data-action="step"]', '[data-action="step"]'):
            with page.expect_response("**/api/replay/action"):
                page.locator(selector).click()
        page.locator("#replay-projection").get_by_text("Open: 0", exact=False).wait_for()
        shot(page, "03-replay")
        page.goto(url + analytics)
        page.locator("#analytics-category").select_option("replay")
        page.locator("#analytics-periods table").wait_for()
        page.locator("#analytics-rr").get_by_text("1 of 1").wait_for()
        page.locator("#analytics-category").select_option("practice")
        stats = page.locator("#analytics-stats")
        stats.get_by_text("-130.50").wait_for()
        for value in ("-120.00", "50.0%", "0.37", "-65.25", "75.50", "-206.00", "206.00"):
            assert value in stats.inner_text(), value
        page.locator("#analytics-group").select_option("symbol")
        page.locator("#analytics-breakdown").get_by_text("NQ", exact=True).wait_for()
        page.locator("#analytics-rules").get_by_text("Honoured the stop").wait_for()
        assert page.locator("#equity polyline").count() == 1
        shot(page, "04-analytics")
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "mobile overflow"
        page.set_viewport_size({"width": 1366, "height": 900})
        stop(proc)
        proc = start(server, port, directory)
        page.goto(url + analytics)
        page.locator("#analytics-category").select_option("practice")
        page.locator("#analytics-stats").get_by_text("-130.50").wait_for()
        assert not errors, errors
        print("journal, replay, analytics and restart walkthrough passed", flush=True)
    finally:
        page.close()
        stop(proc)


def main():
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
                    page.locator("#analytics-stats").get_by_text("18.00").first.wait_for()
                assert not errors, errors
                print(mode,"browser launch and interaction passed",flush=True)
                page.close()
            finally:
                proc.terminate()
                proc.wait(timeout=10)
        walkthrough(browser, directory + "/app")
        browser.close()


if __name__ == "__main__":
    main()
