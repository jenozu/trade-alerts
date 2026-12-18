from fastapi.testclient import TestClient
import pytest
from src.dashboard_practice import create_practice_app
from src.dashboard_workspace import Workspace

def command(c,action,**kwargs):
    return c.post("/api/practice/command",json={"action":action,**kwargs})

def test_isolated_practice_visibility_execution_and_restart(tmp_path):
    path=tmp_path/"practice"
    with TestClient(create_practice_app(path)) as c:
        for url in ("/api/state","/api/health","/api/workspace/status","/api/workspace/journal",
                    "/api/workspace/analytics","/api/workspace/sessions","/api/workspace/coach/period",
                    "/fixtures/ready.json","/docs","/openapi.json"):
            assert c.get(url).status_code==404
        assert c.post("/api/workspace/guided",json={}).status_code==404
        assert c.post("/api/practice/command",json={"action":"view"},headers={"Origin":"https://example.invalid"}).status_code==403
        s=c.get("/api/practice/sessions").json()["items"][0]
        assert set(s)=={"session_id","contract","trading_date"}
        v=command(c,"start",session_id=s["session_id"],confirm=True).json()
        aid=v["attempt_id"]
        assert v["exposure"]=="independent"
        assert v["view"]["analysis"] is None
        assert command(c,"review",attempt_id=aid,confirm=True).status_code==422
        assert command(c,"hindsight",attempt_id=aid,confirm=True).status_code==422
        assert command(c,"review_history",attempt_id=aid,confirm=True).status_code==422
        assert command(c,"seek",attempt_id=aid,cursor_utc="2026-12-10T14:32:00Z").status_code==422
        assert command(c,"submit",attempt_id="wrong",quantity=1,confirm=True).status_code==422
        assert command(c,"plan",attempt_id=aid,direction="long",entry="20004",stop="19990",quantity=2,targets=[["20010",1]],confirm=True).status_code==200
        assert command(c,"submit",attempt_id=aid,quantity=2,confirm=True).status_code==200
        v=command(c,"step",attempt_id=aid).json()
        assert v["view"]["analysis"] is None
        assert v["view"]["practice"]["trade"]["decisions"]=={}
        assert "confirmation_at_entries" not in v["view"]["practice"]
        for d in v["view"]["practice"]["decisions"]:
            assert "snapshot_id" not in d and "confirmation" not in d
        cursor=v["view"]["cursor_utc"]
    with pytest.raises(ValueError): Workspace(path)
    with TestClient(create_practice_app(path)) as c:
        v=command(c,"view").json()
        assert v["attempt_id"]==aid and v["view"]["cursor_utc"]==cursor
        assert not v["view"]["playing"]
        assert command(c,"guided",attempt_id=aid).status_code==422
        v=command(c,"guided",attempt_id=aid,confirm=True).json()
        assert v["exposure"]=="assisted"
        assert command(c,"blind",attempt_id=aid).json()["exposure"]=="assisted"
        assert command(c,"finish",attempt_id=aid,confirm=True).status_code==200
        assert command(c,"blind",attempt_id=aid).status_code==422
        assert command(c,"submit",attempt_id=aid,quantity=1,confirm=True).status_code==422
        assert command(c,"review",attempt_id=aid,confirm=True).status_code==200
        saved=command(c,"save_review",attempt_id=aid,confirm=True)
        assert saved.status_code==200,saved.text
        rid=saved.json()["review"]["review_id"]
        assert command(c,"hindsight",attempt_id=aid,confirm=True).json()["hindsight"]["snapshots"]
        assert command(c,"review_history",attempt_id=aid,confirm=True).json()["review_history"][0]["review_id"]==rid
        assert command(c,"load_review",attempt_id=aid,confirm=True,review_id=rid).json()["review"]["review_id"]==rid
        v=command(c,"start",session_id=s["session_id"],confirm=True).json()
        assert v["exposure"]=="repeated"
        assert command(c,"resume",attempt_id=aid).status_code==422

def test_normal_database_not_accepted(tmp_path):
    path=tmp_path/"normal"
    w=Workspace(path,demo=True)
    w.close()
    with pytest.raises(ValueError):
        with TestClient(create_practice_app(path)): pass
