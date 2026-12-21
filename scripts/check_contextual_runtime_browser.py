"""Actual loopback backend + React, real orchestrator, synthetic source only."""
from threading import Thread, Event
from datetime import datetime, timedelta
from time import perf_counter, sleep
from urllib.request import urlopen
import json
import uvicorn
from playwright.sync_api import sync_playwright
from src import live_first_app
from tests.test_contextual_runtime import short_source

# Only the market observation source is controlled. No API route mocks, no
# synthetic snapshot/sidecar injection, no real provider or recording.
source=short_source()
advance=Event()
first=True
original_step=source.step
def controlled_step():
    global first
    if first or advance.is_set():
        first=False
        advance.clear()
        original_step()
source.step=controlled_step
live_first_app.Synthetic=lambda:source
app=live_first_app.create_app(interval=.2)
server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=8767,log_level="warning"))
thread=Thread(target=server.run,daemon=True)
thread.start()
url="http://127.0.0.1:8767"
try:
    deadline=perf_counter()+30
    while True:
        try:
            with urlopen(url+"/api/health",timeout=1) as response:
                if response.status==200: break
        except OSError:
            if perf_counter()>=deadline: raise
            sleep(.05)
    with sync_playwright() as p:
        browser=p.chromium.launch()
        page=browser.new_page()
        requests=[]
        page.on("request",lambda r:requests.append(r.url))
        started=perf_counter()
        page.goto(url,wait_until="domcontentloaded",timeout=120000)
        panel=page.get_by_role("region",name="Independent contextual levels")
        panel.wait_for(timeout=120000)
        initial_ms=(perf_counter()-started)*1000
        assert "Developing" in panel.get_by_test_id("context-premarket").inner_text()
        assert "Completed" in panel.get_by_test_id("context-london").inner_text()
        assert page.get_by_role("heading",name="NO ANALYSIS",exact=True).count()==1
        assert "WARMING UP" in page.get_by_role("button",name="SNR 4h").inner_text()
        assert page.get_by_text("No scenario supplied.",exact=True).count()==2
        assert page.get_by_role("button",name="Export synthetic levels").is_disabled()
        assert page.locator(".legend [data-drawing-id]").count()==8
        ids=page.locator(".legend [data-drawing-id]").evaluate_all("es=>es.map(e=>e.dataset.drawingId)")
        assert len(set(ids))==8
        assert any("/api/state" in r for r in requests) and not any("/fixtures/" in r for r in requests)
        with urlopen(url+"/api/state") as response:
            env=json.load(response)
        assert env["display"]["contextual_levels"]["fresh"]
        assert env["display"]["contextual_levels"]["snapshot_id"]==env["bundle"]["snapshot"]["snapshot_id"]
        assert env["display"]["contextual_levels"]["as_of_utc"]==env["bundle"]["snapshot"]["as_of_utc"]
        assert "contextual_levels" not in env["bundle"]
        # Four controlled 30s increments from 09:28 to 09:30. Wait for the
        # actual publication on each step rather than sleeping blindly.
        context_ms=[env["display"]["contextual_processing_ms"]]
        update_ms=[]
        from playwright.sync_api import expect
        initial_cutoff=datetime.fromisoformat(env["bundle"]["snapshot"]["as_of_utc"])
        assert initial_cutoff==source.now
        assert initial_cutoff.astimezone(__import__("zoneinfo").ZoneInfo("America/New_York")).strftime("%H:%M:%S")=="09:28:00"
        for i in range(1,5):
            before=env["bundle"]["snapshot"]["snapshot_id"]
            expected=initial_cutoff+timedelta(seconds=30*i)
            start=perf_counter()
            advance.set()
            deadline=start+30
            while True:
                with urlopen(url+"/api/state",timeout=3) as response:
                    candidate=json.load(response)
                if candidate.get("bundle") and candidate["status"]!="updating":
                    snapshot=candidate["bundle"]["snapshot"]
                    if datetime.fromisoformat(snapshot["as_of_utc"])==expected:
                        assert snapshot["snapshot_id"]!=before
                        env=candidate
                        break
                assert perf_counter()<deadline, ("expected cutoff",expected,"actual",source.now,candidate.get("status"))
                sleep(.05)
            # A backend publication alone is not the browser acceptance gate.
            # Confirm that React has consumed this exact snapshot before advancing.
            expect(page.locator(".provenance")).to_contain_text(env["bundle"]["snapshot"]["snapshot_id"],timeout=10000)
            update_ms.append((perf_counter()-start)*1000)
            context_ms.append(env["display"]["contextual_processing_ms"])
            assert env["display"]["contextual_levels"]["fresh"]
            assert env["display"]["contextual_levels"]["as_of_utc"]==env["bundle"]["snapshot"]["as_of_utc"]
        assert env["display"]["contextual_levels"]["readiness"]["premarket"]["status"]=="final"
        assert env["display"]["contextual_levels"]["readiness"]["overnight"]["status"]=="final"
        expect(panel.get_by_test_id("context-premarket")).to_contain_text("Completed",timeout=10000)
        expect(panel.get_by_test_id("context-overnight")).to_contain_text("Completed")
        assert page.locator(".legend [data-drawing-id]").evaluate_all("es=>es.map(e=>e.dataset.drawingId)")==ids
        assert page.locator("svg.chart").get_by_text("Entry zone",exact=True).count()==0
        page.screenshot(path="contextual-runtime-dashboard.png",full_page=True)
        print("CONTEXT_BROWSER_METRICS",json.dumps(dict(initial_ms=initial_ms,update_ms=update_ms,contextual_processing_ms=context_ms)))
        browser.close()
finally:
    server.should_exit=True
    thread.join(timeout=15)
