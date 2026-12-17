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
    assert len([x for x in data["timeline"] if x["kind"]=="snapshot"])==1
    assert all(x["available_at_utc"]<=at(0).replace("+00:00",".000000+00:00") for x in data["timeline"])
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

def test_manual_journal_and_csv(workspace):
    w,c=workspace
    base="/api/workspace/journal"
    create={"category":"actual","instrument_key":"synthetic:example","direction":"long","confirm":True}
    assert c.post(base,json=create).status_code==403
    create["category"]="replay"
    create.update(planned_entry="20004",planned_stop="19990",planned_quantity=2)
    res=c.post(base,json=create)
    assert res.status_code==200,res.text
    data=res.json()["data"];tid=data["trade_id"];url=base+"/"+tid
    common={"category":"replay","expected_record_id":data["record_id"]}
    fill={"side":"buy","quantity":2,"executed_at":at(30),"price":"20004",**common}
    assert c.post(url+"/fills",json=fill).status_code==422
    assert c.post(url+"/fills",json={**fill,"confirm":True}).status_code==200
    assert c.post(url+"/fills",json={**fill,"confirm":True}).status_code==409
    d=c.get(url,params=params()).json()["data"]
    common["expected_record_id"]=d["history"][-1]["record_id"]
    csv={**common,"content":"\n".join(["side,time,price,qty,contract","sell,2026-12-10T14:30:00Z,20008,1,MNQZ26","sell,2026-12-10T14:31:00Z,20009,1,MNQZ26",""]),
         "mapping":{"side":"side","timestamp":"time","price":"price","quantity":"qty","contract":"contract"},
         "source":"dashboard-test","scope":"one-trade"}
    p=c.post(url+"/csv/preview",json=csv)
    assert p.status_code==200,p.text
    preview=p.json()["data"]
    assert not preview["preview"]["errors"]
    assert preview["preview_token"]
    assert c.post(url+"/csv/import",json={**csv,"preview_token":"wrong","confirm":True}).status_code==409
    imported=c.post(url+"/csv/import",json={**csv,"preview_token":preview["preview_token"],"confirm":True})
    assert imported.status_code==200,imported.text
    assert not imported.json()["data"]["result"]["errors"]
    d=c.get(url,params=params()).json()["data"]
    assert d["trade"]["metrics"]["net_realized_usd"] is None
    common["expected_record_id"]=d["history"][-1]["record_id"]
    p=c.post(url+"/csv/preview",json={**csv,**common}).json()["data"]
    assert all(row["status"]=="duplicate" for row in p["preview"]["rows"])
    assert c.post(url+"/notes",json={**common,"text":"Distraction reported","observations":["distraction_during_execution"],"confirm":True}).status_code==200

def test_session_sequence_and_explicit_hindsight(workspace):
    w,c=workspace
    sid=w.store.sessions_at(at(0))[0]["session_id"]
    url="/api/workspace/sessions/"+sid
    base=c.get(url,params={"cutoff_utc":at(0),"category":"replay"}).json()["data"]
    candle=next(x for x in base["timeline"] if x["kind"]=="candle")
    early=c.get(url,params={"cutoff_utc":candle["available_at_utc"],"through_sequence":candle["sequence"],"category":"replay"})
    assert early.status_code==200,early.text
    assert early.json()["data"]["snapshot"] is None
    assert c.get(url,params={"cutoff_utc":at(5),"through_sequence":candle["sequence"]}).status_code==422
    assert c.post(url+"/hindsight",json={"cursor_utc":at(0),"horizon_utc":at(240),"category":"replay"}).status_code==422
    later=c.post(url+"/hindsight",json={"cursor_utc":at(0),"horizon_utc":at(240),"category":"replay","confirm":True})
    assert later.status_code==200,later.text
    assert later.json()["data"]["label"].startswith("HINDSIGHT ONLY")
    assert later.json()["data"]["candle_count"]>base["candle_count"]

def test_preferences_coach_goals_and_history(workspace):
    w,c=workspace
    base="/api/workspace"
    assert c.get(base+"/preferences").json()["data"]["default_timeframe"]=="1m"
    assert c.post(base+"/preferences",json={"default_timeframe":"5m","educational_mode":True,"replay_speed":10}).status_code==200
    assert c.post(base+"/preferences",json={"provider_retention":True}).status_code==422
    assert w.preferences()["replay_speed"]==10
    goal=c.post(base+"/coach/goals",json={"category":"replay","text":"Respect planned size","rule_id":"position_size","confirm":True})
    assert goal.status_code==200,goal.text
    assert c.get(base+"/coach/goals",params=params()).json()["data"]["items"][0]["text"]=="Respect planned size"
    assert c.get(base+"/coach/goals",params=params("actual")).json()["data"]["items"]==[]
    body={**params(),"scope":"trade","subject":"dashboard-demo-trade","confirm":True}
    result=c.post(base+"/coach/reviews",json=body)
    assert result.status_code==200,result.text
    review_id=result.json()["data"]["review_id"]
    history=c.get(base+"/coach/reviews",params={**params(),"scope":"trade","subject":"dashboard-demo-trade"}).json()["data"]["items"]
    assert history[0]["review_id"]==review_id
    assert "body" not in history[0]
    assert c.get(base+"/coach/reviews/"+review_id,params=params()).json()["data"]["body"]
    assert c.get(base+"/coach/reviews/"+review_id,params={**params(),"cutoff_utc":at(0)}).status_code==404


def test_synthetic_recorder_borrowed_store(tmp_path):
    from src.dashboard_workspace import SyntheticRecorder
    from src.live_first_app import create_app
    import json
    from pathlib import Path
    with pytest.raises(ValueError): create_app("mock",workspace_directory=tmp_path,record_synthetic=True)
    with pytest.raises(ValueError): create_app("synthetic",record_synthetic=True)
    w=Workspace(tmp_path/"capture")
    try:
        rec=SyntheticRecorder(w)
        snapshot=json.loads(Path("tests/fixtures/live_first/ready.json").read_text())
        bundle={"snapshot":snapshot,"candles":{"1m":[snapshot["last_completed_candle"]]}}
        rec.publish(bundle)
        assert w.recording_status=="enabled"
        assert w.store.latest_snapshot_at(snapshot["session_id"],snapshot["analysis_at_utc"])==snapshot
        rec.close()
        assert w.store.sessions_at(snapshot["analysis_at_utc"])
        invalid={"snapshot":{"instrument":{"data_source":"projectx_live"}}}
        rec.publish(invalid)
        assert w.recording_status=="failed"
    finally: w.close()

def test_actual_markers_only_explicit_links(tmp_path):
    from tests.test_trading_journal import actual_instrument,add
    from tests.test_session_storage import ready,T
    from src.session_storage import SessionStorage
    from src.trading_journal import TradingJournal
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    s=ready()
    i=actual_instrument()
    s["instrument"]=i
    s["last_completed_candle"]["instrument"]=i
    s["provenance"]["analysis_origin"]="engine_recorded"
    # Entirely fabricated fixture. This is NOT a provider retention approval.
    with SessionStorage(tmp_path,retention_approval="SYNTHETIC TEST ONLY") as store:
        store.publish({"snapshot":s,"candles":{"1m":[s["last_completed_candle"]]}})
        j=TradingJournal(store)
        tid=j.create(category="actual",instrument=i,direction="long")
        fid=add(j,tid,"buy",1,20000,1)
        add(j,tid,"sell",1,20004,60)
        j.associate(tid,decision_id=fid,decision_at=T,session_id=s["session_id"],snapshot_id=s["snapshot_id"])
    w=Workspace(tmp_path)
    try:
        app=FastAPI()
        app.state.workspace=w
        install_workspace(app)
        with TestClient(app) as c:
            path="/api/workspace/sessions/"+s["session_id"]
            data=c.get(path,params=params("actual"))
            assert data.status_code==200,data.text
            d=data.json()["data"]
            assert [m["fill_id"] for m in d["markers"]]==[fid]
            assert d["performance"]["trade_ids"]==[tid]
            assert c.get(path,params=params("replay")).json()["data"]["markers"]==[]
    finally: w.close()

def test_journal_date_direction_filters(workspace):
    _,c=workspace
    url="/api/workspace/journal"
    assert c.get(url,params={**params(),"date_from":"2026-12-10","date_to":"2026-12-10","direction":"long"}).json()["data"]["total"]==1
    assert c.get(url,params={**params(),"date_from":"2026-12-11"}).json()["data"]["total"]==0
    assert c.get(url,params={**params(),"direction":"short"}).json()["data"]["total"]==0
    assert c.get(url,params={**params(),"date_from":"2026-12-11","date_to":"2026-12-10"}).status_code==422
