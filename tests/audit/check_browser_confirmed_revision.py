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
exec(compile(code.replace(old,new),str(source),"exec"),{"__name__":"__main__"})
