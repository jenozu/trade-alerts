"""Final audit-only probes; entirely fabricated data, no provider, network or credentials."""
from datetime import datetime,timezone
import json
from fastapi import FastAPI
from fastapi.testclient import TestClient
from src.dashboard_workspace import Workspace,install_workspace
from src.dashboard_practice import create_practice_app
from src.live_first_app import create_app
from examples.live_first_market_replay import at

def test_s007_unmapped_csv_field_survives_preview_commit_restart(tmp_path):
    path=tmp_path/"synthetic"
    w=Workspace(path,demo=True)
    app=FastAPI()
    app.state.workspace=w
    install_workspace(app)
    marker="FABRICATED_UNMAPPED_METADATA_SENTINEL"
    try:
        with TestClient(app) as c:
            base="/api/workspace/journal"
            create={"category":"replay","instrument_key":"synthetic:example","direction":"long","confirm":True,
                    "planned_entry":"20004","planned_stop":"19990","planned_quantity":2}
            r=c.post(base,json=create)
            assert r.status_code==200
            data=r.json()["data"];tid=data["trade_id"];url=base+"/"+tid
            common={"category":"replay","expected_record_id":data["record_id"]}
            fill={**common,"side":"buy","quantity":2,"executed_at":at(30),"price":"20004","confirm":True}
            assert c.post(url+"/fills",json=fill).status_code==200
            def params():
                return {"category":"replay","cutoff_utc":datetime.now(timezone.utc).isoformat()}
            d=c.get(url,params=params()).json()["data"]
            common["expected_record_id"]=d["history"][-1]["record_id"]
            csv={**common,"content":"side,time,price,qty,contract,unused_metadata\nsell,2026-12-10T14:30:00Z,20008,2,MNQZ26,"+marker+"\n",
                 "mapping":{"side":"side","timestamp":"time","price":"price","quantity":"qty","contract":"contract"},
                 "source":"audit-synthetic","scope":"one-trade"}
            r=c.post(url+"/csv/preview",json=csv)
            assert r.status_code==200
            data=r.json()["data"]
            assert not data["preview"]["errors"]
            assert marker in json.dumps(data["preview"])
            r=c.post(url+"/csv/import",json={**csv,"preview_token":data["preview_token"],"confirm":True})
            assert r.status_code==200
            assert marker in json.dumps(c.get(url,params=params()).json()["data"])
    finally:
        w.close()
    w=Workspace(path,demo=True)
    try:
        assert marker in json.dumps(w.journal.get(tid))
    finally:
        w.close()

def test_two_clients_shared_attempt_exposure_and_stale_attempt_rejected(tmp_path):
    app=create_practice_app(tmp_path/"practice")
    with TestClient(app) as a:
        b=TestClient(app)
        try:
            def call(client,action,**kwargs):
                return client.post("/api/practice/command",json={"action":action,**kwargs})
            sid=a.get("/api/practice/sessions").json()["items"][0]["session_id"]
            first=call(a,"start",session_id=sid,confirm=True).json()
            old=first["attempt_id"]
            assert first["exposure"]=="independent"
            assert call(b,"view").json()["view"]["analysis"] is None
            assert call(b,"timeframe",attempt_id=old,timeframe="5m").json()["view"]["analysis"] is None
            assert call(b,"seek",attempt_id=old,cursor_utc="2026-12-10T14:32:00Z").status_code==422
            assert call(a,"guided",attempt_id=old,confirm=True).json()["exposure"]=="assisted"
            assert call(b,"blind",attempt_id=old).json()["exposure"]=="assisted"
            assert call(a,"finish",attempt_id=old,confirm=True).status_code==200
            new=call(a,"start",session_id=sid,confirm=True).json()
            assert new["attempt_id"]!=old
            assert new["exposure"]=="repeated"
            assert call(b,"step",attempt_id=old).status_code==422
            assert call(b,"review_history",attempt_id=new["attempt_id"],confirm=True).status_code==422
            assert call(b,"view").json()["view"]["analysis"] is None
        finally:
            b.close()

def test_actual_app_host_and_practice_origin_guards(tmp_path):
    # No lifespan for live app; no worker/provider connection.
    with_client=TestClient(create_app(mode="synthetic"))
    try:
        assert with_client.get("/api/state",headers={"Host":"untrusted.invalid"}).status_code==400
        assert with_client.get("/api/state").headers["cache-control"]=="no-store"
    finally:
        with_client.close()
    with TestClient(create_practice_app(tmp_path/"practice")) as c:
        assert c.get("/api/practice/sessions",headers={"Origin":"https://untrusted.invalid"}).status_code==403
        assert c.post("/api/practice/command",json={"action":"view","unexpected":"synthetic"}).status_code==422
        assert c.post("/api/practice/command",content=b"x"*64001,headers={"Content-Type":"application/json"}).status_code==413
