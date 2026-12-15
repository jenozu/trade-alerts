"""Audit-only copy of original browser flow with one stronger synchronization seam.
Executes original synthetic browser test, not a production modification.
"""
from pathlib import Path
source=Path("scripts/check_dashboard_workspace_browser.py")
code=source.read_text(encoding="utf-8")
old='    page.get_by_role("button",name="Confirm journal record").click()\n    expect(page.get_by_role("heading",name="Append journal record")).to_be_visible()\n'
new='''    with page.expect_response(lambda r: r.request.method=="POST" and "/api/workspace/journal/" in r.url and r.url.endswith("/fills")) as fill_response:
        page.get_by_role("button",name="Confirm journal record").click()
    assert fill_response.value.ok, fill_response.value.status
    # Wait for the persisted new revision, not a heading present before the write.
    expect(page.get_by_text("Local journal updated. Reloaded latest revision.",exact=True)).to_be_visible()
    expect(page.get_by_role("heading",name="Recorded executions (selected category)")).to_be_visible()
    expect(page.get_by_role("button",name="Confirm journal record")).to_be_enabled()
    expect(page.get_by_role("heading",name="Append journal record")).to_be_visible()
'''
assert code.count(old)==1
code=code.replace(old,new)
# The original fixture imports an exit with unknown costs at the same timestamp
# as the first demo exit. Require exact gross/unknown net semantics, not a fictitious net chart.
analytics_old='    page.get_by_role("button",name="Generate report").click()\n    expect(page.get_by_role("heading",name="Financial performance · replay")).to_be_visible()\n    expect(page.get_by_role("img",name="Backend realized equity curve")).to_be_visible()\n'
analytics_new='''    with page.expect_response(lambda r: "/api/workspace/analytics?" in r.url and r.request.method=="GET") as report:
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
'''
assert code.count(analytics_old)==1
exec(compile(code.replace(analytics_old,analytics_new),str(source),"exec"),{"__name__":"__main__"})
