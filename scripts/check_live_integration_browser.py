"""Actual backend-to-React check; run only after dashboard build and local server."""
import json,time
from urllib.request import urlopen
from playwright.sync_api import sync_playwright

URL="http://127.0.0.1:8765"
with sync_playwright() as p:
    browser=p.chromium.launch()
    page=browser.new_page()
    requests=[]
    page.on("request",lambda r:requests.append(r.url))
    page.goto(URL)
    page.locator(".provenance").wait_for(timeout=240000)
    assert "engine_reconstructed" in page.locator(".provenance").inner_text()
    # Status banners can coexist with the mode banner during recalculation.
    mode_banner=page.locator(".banner:not(.updating):not(.warming)")
    assert mode_banner.count()==1
    assert "Backend engine output" in mode_banner.inner_text()
    assert any("/api/state" in r for r in requests)
    assert not any("/fixtures/" in r for r in requests)
    assert page.get_by_role("button",name="SNR 4h",exact=True).count()==1
    page.screenshot(path="integration-dashboard.png",full_page=True)
    # Force a failed browser transport, independent of the backend health.
    page.route("**/api/state",lambda route:route.abort())
    page.get_by_role("heading",name="NO ANALYSIS",exact=True).wait_for(timeout=10000)
    browser.close()
