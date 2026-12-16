"""Browser check against the actual local FastAPI/React synthetic application."""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

URL="http://127.0.0.1:8765"
OUT=Path("dashboard-feature-screenshots")
OUT.mkdir(exist_ok=True)

with sync_playwright() as p:
    browser=p.chromium.launch()
    page=browser.new_page(viewport={"width":1440,"height":1100})
    page.on("dialog", lambda dialog: dialog.accept())
    page.goto(URL)
    expect(page.get_by_role("heading",name="Live Trading",exact=True)).to_be_visible()
    def go(name):
        page.get_by_role("button",name=name,exact=True).click()
        expect(page.get_by_role("heading",name=name,exact=True)).to_be_visible()
    def snap(name):
        page.screenshot(path=str(OUT/(name+".png")),full_page=True)
    if "--restart" not in sys.argv:
        page.locator(".provenance").wait_for(timeout=240000)
        snap("01-live-trading")
    go("Trading Journal")
    expect(page.get_by_text("SYNTHETIC DEMONSTRATION",exact=False)).to_be_visible()
    expect(page.get_by_label("Category",exact=True)).to_have_value("replay")
    page.get_by_role("button",name="Load journal",exact=True).click()
    expect(page.get_by_role("button",name="dashboard-demo-trade",exact=True)).to_be_visible()
    if "--restart" in sys.argv:
        expect(page.get_by_text("2 records",exact=True)).to_be_visible()
        expect(page.get_by_text("browser_synthetic",exact=True)).to_be_visible()
        go("Settings")
        expect(page.get_by_label("Default timeframe",exact=True)).to_have_value("5m")
        snap("09-restart-journal")
        browser.close()
        sys.exit(0)
    expect(page.get_by_text("1 records",exact=True)).to_be_visible()
    snap("02-journal")
    page.get_by_role("button",name="dashboard-demo-trade",exact=True).click()
    expect(page.get_by_role("heading",name="Trade Detail · dashboard-demo-trade")).to_be_visible()
    expect(page.get_by_role("heading",name="Immutable revision history")).to_be_visible()
    snap("03-trade-detail")
    page.get_by_label("Category",exact=True).select_option("actual")
    page.get_by_role("button",name="Load journal",exact=True).click()
    expect(page.get_by_text("No journal records for this category and cutoff.")).to_be_visible()
    page.get_by_label("Category",exact=True).select_option("replay")
    page.get_by_role("button",name="Load available MNQ contracts").click()
    page.get_by_label("Exact contract").select_option("synthetic:example")
    page.get_by_label("Planned entry",exact=True).fill("20004")
    page.get_by_label("Initial stop",exact=True).fill("19990")
    page.get_by_label("Planned quantity",exact=True).fill("2")
    page.get_by_label("Setup type",exact=True).fill("browser_synthetic")
    page.get_by_role("button",name="Save manual trade plan").click()
    expect(page.get_by_role("heading",name="Append journal record")).to_be_visible()
    page.get_by_label("Execution quantity").fill("2")
    page.get_by_label("Execution time UTC").fill("2026-12-10T14:28:30Z")
    page.get_by_label("Execution price").fill("20004")
    with page.expect_response(lambda r: r.request.method=="POST" and "/api/workspace/journal/" in r.url and r.url.endswith("/fills")) as fill_response:
        page.get_by_role("button",name="Confirm journal record").click()
    assert fill_response.value.ok, fill_response.value.status
    expect(page.get_by_text("Local journal updated. Reloaded latest revision.",exact=True)).to_be_visible()
    expect(page.get_by_role("heading",name="Recorded executions (selected category)")).to_be_visible()
    expect(page.get_by_role("button",name="Confirm journal record")).to_be_enabled()
    expect(page.get_by_role("heading",name="Append journal record")).to_be_visible()
    page.get_by_label("Record type").select_option("csv")
    page.get_by_label("CSV file").set_input_files({"name":"synthetic.csv","mimeType":"text/csv","buffer":b"side,time,price,qty,contract\nsell,2026-12-10T14:30:00Z,20008,2,MNQZ26\n"})
    for key,value in {"side":"side","timestamp":"time","price":"price","quantity":"qty","contract":"contract"}.items():
        page.get_by_label("CSV column: "+key,exact=True).fill(value)
    page.get_by_role("button",name="Preview CSV").click()
    expect(page.get_by_text("Validated. Confirm to import.")).to_be_visible()
    snap("03b-csv-preview")
    page.get_by_role("button",name="Confirm CSV import").click()
    expect(page.get_by_role("heading",name="CSV import result")).to_be_visible()
    snap("03c-csv-import")
    page.get_by_role("button",name="Reload trade after import").click()
    expect(page.get_by_role("heading",name="Append journal record")).to_be_visible()
    go("Session Review")
    page.get_by_role("button",name="Load sessions").click()
    expect(page.get_by_label("Recorded session")).to_have_value("synthetic:example")
    page.get_by_role("button",name="Inspect session").click()
    expect(page.get_by_role("heading",name="Published snapshot timeline and revisions")).to_be_visible()
    expect(page.get_by_role("img",name="Interactive MNQ candlestick chart")).to_be_visible()
    snap("04-session-review")
    # Navigate to a specific event, then reveal later data separately.
    event=page.get_by_label("Recorded event")
    expect(event.locator("option")).not_to_have_count(1)
    event.select_option(index=1)
    expect(page.get_by_text("Cursor:",exact=False)).to_be_visible()
    page.get_by_role("button",name="Reveal hindsight").click()
    expect(page.get_by_role("heading",name="HINDSIGHT ONLY",exact=True)).to_be_visible()
    snap("04b-hindsight")
    go("Market Replay")
    page.get_by_role("button",name="Load sessions").click()
    expect(page.get_by_label("Recorded session")).to_have_value("synthetic:example")
    page.get_by_role("button",name="Start guided replay").click()
    expect(page.get_by_role("heading",name="Guided playback cursor")).to_be_visible()
    prior=page.get_by_label("Seek UTC").input_value()
    page.get_by_role("button",name="Step candle").click()
    expect(page.get_by_label("Seek UTC")).not_to_have_value(prior)
    expect(page.get_by_text("Blind Practice and execution controls are unavailable",exact=False)).to_be_visible()
    snap("05-guided-replay")
    assert page.request.post(URL+"/api/workspace/guided",data={"action":"start","session_id":"synthetic:example","mode":"blind"}).status==422
    assert page.request.post(URL+"/api/workspace/blind",data={}).status==404
    go("Performance Analytics")
    with page.expect_response(lambda r: "/api/workspace/analytics?" in r.url and r.request.method=="GET") as report:
        page.get_by_role("button",name="Generate report").click()
    assert report.value.ok, report.value.status
    from decimal import Decimal
    summary=report.value.json()["data"]["report"]["summary"]
    assert Decimal(summary["gross"]["value"])==34
    assert summary["net"]["value"] is None
    assert [Decimal(x["realized_pnl_usd"]) for x in summary["gross_equity"]["points"]]==[20,34]
    assert [x["realized_pnl_usd"] for x in summary["net_equity"]["points"]]==[None,None]
    expect(page.get_by_role("heading",name="Financial performance · replay")).to_be_visible()
    expect(page.get_by_text("Equity curve unavailable.",exact=True)).to_be_visible()
    expect(page.get_by_role("img",name="Backend realized equity curve")).to_have_count(0)
    snap("06-analytics")
    go("Trading Coach")
    page.get_by_role("button",name="Load trades").click()
    page.get_by_label("Coach trade").select_option("dashboard-demo-trade")
    page.get_by_role("button",name="Review trade").click()
    expect(page.get_by_role("heading",name="Decision Time",exact=True)).to_be_visible()
    snap("07-coach")
    page.get_by_role("button",name="Load goals").click()
    page.get_by_label("Goal text").fill("Respect planned size")
    page.get_by_label("Tracked criterion").select_option("position_size")
    page.get_by_role("button",name="Define goal").click()
    expect(page.get_by_text("Respect planned size",exact=True)).to_be_visible()
    page.get_by_role("button",name="Save review",exact=True).click()
    expect(page.get_by_role("heading",name="Immutable saved review")).to_be_visible()
    snap("07b-coach-history")
    go("Settings")
    expect(page.get_by_role("heading",name="Local configuration")).to_be_visible()
    page.get_by_label("Default timeframe",exact=True).select_option("5m")
    page.get_by_role("button",name="Save preferences").click()
    expect(page.get_by_text("Preferences saved.",exact=False)).to_be_visible()
    snap("08-settings")
    go("Live Trading")
    # The mode banner is the plain .banner; UPDATING/WARMING UP status banners
    # (.banner.updating/.banner.warming) may legitimately appear beside it.
    mode_banner = page.locator(".banner:not(.updating):not(.warming)")
    expect(mode_banner).to_have_count(1)
    expect(mode_banner).to_contain_text("Backend engine output")
    browser.close()
