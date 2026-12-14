"""Real engine-backed workspace API tests; no provider or network."""
from datetime import datetime, timezone, timedelta
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from src.dashboard_workspace import Workspace, install_workspace
from examples.live_first_market_replay import at


@pytest.fixture
def workspace(tmp_path):
    w=Workspace(tmp_path/"private",demo=True)
    app=FastAPI()
    app.state.workspace=w
    install_workspace(app)
    try:
        with TestClient(app) as client:
            yield w,client
    finally:
        w.close()


def params(category="replay"):
    return {"category":category,"cutoff_utc":datetime.now(timezone.utc).isoformat()}


def test_journal_category_and_unknown(workspace):
    w,c=workspace
    result=c.get("/api/workspace/journal",params=params()).json()
    assert result["category"]=="replay"
    assert result["data"]["total"]==1
    assert result["data"]["items"][0]["metrics"]["gross_realized_usd"]=="18"
    assert c.get("/api/workspace/journal",params=params("actual")).json()["data"]["total"]==0
    url="/api/workspace/journal/dashboard-demo-trade"
    assert c.get(url,params=params("actual")).status_code==404
    assert c.get(url,params=params()).json()["data"]["history"]
    assert c.get("/api/workspace/journal",params=dict(category="replay",cutoff_utc=at(0))).json()["data"]["total"]==0
    assert c.get("/api/workspace/journal",params=dict(category="all",cutoff_utc=at(0))).status_code==422
    assert c.get("/api/workspace/journal",params=dict(category="replay",cutoff_utc="2099-01-01T00:00:00Z")).status_code==422
    assert c.get("/api/workspace/status").headers["Cache-Control"]=="no-store"


def test_reports_use_engines(workspace):
    w,c=workspace
    report=c.get("/api/workspace/analytics",params=params())
    assert report.status_code==200,report.text
    data=report.json()["data"]["report"]
    assert data["summary"]["gross"]["value"]=="18"
    assert data["summary"]["net_outcomes"]["profit_factor"] is None
    coach=c.get("/api/workspace/coach/trade/dashboard-demo-trade",params=params())
    assert coach.status_code==200,coach.text
    assert "decision_time" in coach.json()["data"]


def test_session_cutoff_and_guided_only(workspace):
    w,c=workspace
    sid=w.store.sessions_at(at(0))[0]["session_id"]
    response=c.get("/api/workspace/sessions/"+sid,params={"cutoff_utc":at(0),"timeframe":"1m"})
    assert response.status_code==200,response.text
    data=response.json()["data"]
    assert len(data["timeline"])==1
    assert all(b["completed"] for b in data["candles"])
    guided="/api/workspace/guided"
    assert c.post(guided,json={"action":"start","session_id":sid,"mode":"blind"}).status_code==422
    first=c.post(guided,json={"action":"start","session_id":sid,"timeframe":"1m"})
    assert first.status_code==200,first.text
    assert first.json()["data"]["mode"]=="guided"
    assert first.json()["data"]["assisted"] is True
    second=c.post(guided,json={"action":"step"}).json()["data"]
    assert second["cursor_utc"]>=first.json()["data"]["cursor_utc"]
    assert c.post(guided,json={"action":"seek","cursor_utc":"2099-01-01T00:00:00Z"}).status_code==422
    assert c.post(guided,json={"action":"start","session_id":sid},headers={"Origin":"https://example.invalid"}).status_code==403
    assert c.post("/api/workspace/blind",json={}).status_code==404


def test_restart(tmp_path):
    directory=tmp_path/"demo"
    w=Workspace(directory,demo=True)
    w.close()
    w=Workspace(directory,demo=True)
    try:
        assert len(w.journal.list(category="replay"))==1
        assert w.replay is None
    finally:
        w.close()


def test_disabled_workspace():
    app=FastAPI()
    install_workspace(app)
    with TestClient(app) as c:
        assert not c.get("/api/workspace/status").json()["data"]["available"]
        assert c.get("/api/workspace/journal",params=params()).status_code==503
