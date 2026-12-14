"""Actual isolated backend browser flow, synthetic only."""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
URL="http://127.0.0.1:8766"
OUT=Path("dashboard-feature-screenshots")
OUT.mkdir(exist_ok=True)
with sync_playwright() as p:
    browser=p.chromium.launch()
    page=browser.new_page(viewport={"width":1440,"height":1100})
    page.on("dialog",lambda dialog:dialog.accept())
    page.goto(URL)
    expect(page.get_by_role("heading",name="Blind Practice",exact=True)).to_be_visible()
    for path in ("/api/state","/api/workspace/journal","/api/workspace/sessions","/api/workspace/analytics","/fixtures/ready.json"):
        assert page.request.get(URL+path).status==404
    def click(name): page.get_by_role("button",name=name,exact=True).click()
    def snap(name): page.screenshot(path=str(OUT/(name+".png")),full_page=True)
    if "--restart" in sys.argv:
        expect(page.get_by_role("heading",name="Post-practice coaching")).to_be_visible()
        click("Load attempt history")
        expect(page.get_by_role("button",name="Resume attempt")).to_be_visible()
        snap("12-practice-restart")
    else:
        click("Start practice attempt")
        expect(page.get_by_text("independent",exact=True)).to_be_visible()
        expect(page.get_by_text("Assistant analysis intentionally hidden in blind mode.",exact=True)).to_be_visible()
        page.get_by_label("Planned entry").fill("20004")
        page.get_by_label("Planned stop").fill("19990")
        page.get_by_label("Planned contracts").fill("2")
        page.get_by_label("Targets price:quantity, comma separated").fill("20010:1")
        click("Create simulated plan")
        click("Submit simulated order")
        click("Step candle")
        expect(page.get_by_text("Assistant analysis intentionally hidden in blind mode.",exact=True)).to_be_visible()
        snap("10-blind-practice")
        click("Guided mode")
        expect(page.get_by_text("assisted",exact=True)).to_be_visible()
        snap("10b-assisted-practice")
        click("Finish and unlock review")
        expect(page.get_by_role("heading",name="Post-practice coaching")).to_be_visible()
        click("Review attempt")
        expect(page.get_by_text("Review Cutoff Utc",exact=True)).to_be_visible()
        snap("11-practice-coaching")
        click("Save attempt review")
        expect(page.get_by_text("Review Id",exact=True)).to_be_visible()
    browser.close()
