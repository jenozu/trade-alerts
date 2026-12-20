"""Synthetic-only MVP3 workflow tests: executed against the authoritative ledger.

No provider, credentials, actual brokerage data or account operations.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import threading
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

import pytest

from app_modular.mvp3 import Workbench, SYNTHETIC_MNQ
from app_modular.mvp3_server import PORT, handler_for
from examples.live_first_market_replay import populate, T


def ts(n=0):
    return (datetime.fromisoformat(T)+timedelta(seconds=n)).isoformat()


def manual_actual():
    return {"symbol":"MNQ", "contract_id":"CON.F.US.MNQ.TEST",
            "contract_name":"MNQZ26", "tick_size":.25, "tick_value":.5,
            "point_multiplier":2, "currency":"USD",
            "rollover_id":"synthetic-verified-test-metadata",
            "data_source":"recorded", "metadata_verified":True}


def actual(w, direction="long", **kw):
    return w.create({"category":"actual", "instrument":manual_actual(),
                     "direction":direction, **kw})["trade_id"]


def fill(w, trade_id, side, price, qty, second, commission=None, fees=None):
    return w.fill({"trade_id":trade_id,"side":side,"price":price,"quantity":qty,
                   "executed_at":ts(second),"commission":commission,"fees":fees})


@pytest.mark.parametrize("direction",["long","short"])
def test_full_fifo_partial_exits_fees_and_analytics(direction):
    with Workbench() as w:
        tid=actual(w,direction,setup="sweep_retest")
        entry,exit_ = ("buy","sell") if direction=="long" else ("sell","buy")
        mirror=lambda p: p if direction=="long" else 40000-p
        fill(w,tid,entry,mirror(20000),2,0,2,0)
        fill(w,tid,entry,mirror(20005),1,1,1,0)
        mid=fill(w,tid,exit_,mirror(20010),1,2,1,0)
        assert Decimal(mid["metrics"]["gross_realized_usd"])==20
        assert Decimal(mid["metrics"]["net_realized_usd"])==18
        assert mid["metrics"]["status"]=="open"
        last=fill(w,tid,exit_,mirror(20008),2,3,2,0)
        assert last["metrics"]["status"]=="closed"
        assert Decimal(last["metrics"]["gross_realized_usd"])==42
        assert Decimal(last["metrics"]["net_realized_usd"])==36
        report=w.state("actual",group_by="setup")["report"]
        assert Decimal(report["summary"]["net"]["value"])==36
        assert report["summary"]["net_outcomes"]["wins"]==1
        assert report["summary"]["net_outcomes"]["known_count"]==1
        assert report["groups"][0]["key"]=="sweep_retest"
        assert w.state("replay")["report"]["summary"]["closed_count"]==0


def test_unknown_fees_incomplete_and_reject_invalid_sequences():
    with Workbench() as w:
        tid=w.create({"category":"replay","direction":"long"})["trade_id"]
        fill(w,tid,"buy",20000,2,0,0,0)
        with pytest.raises(ValueError):
            fill(w,tid,"sell",20000.1,1,1,0,0)
        with pytest.raises(ValueError):
            fill(w,tid,"sell",20001,3,1,0,0)
        partial=fill(w,tid,"sell",20001,1,1,None,0)
        assert partial["metrics"]["status"]=="open"
        assert Decimal(partial["metrics"]["gross_realized_usd"])==2
        assert partial["metrics"]["net_realized_usd"] is None
        s=w.state("replay")["report"]["summary"]
        assert s["open_count"]==1
        assert s["net"]["value"] is None
        assert s["net_equity"]["maximum_drawdown_usd"] is None
        assert len(w.state("actual")["trades"])==0
        idea=w.create({"category":"hypothetical","direction":"long"})
        with pytest.raises(ValueError):
            fill(w,idea["trade_id"],"buy",20000,1,2,0,0)


def test_import_preview_dedup_and_no_raw_csv_exposure():
    with Workbench() as w:
        tid=w.create({"category":"replay","direction":"long"})["trade_id"]
        csv="side,timestamp,price,quantity,contract,commission,fees,execution_id\n"+\
            f"buy,{ts()},20000,2,MNQZ26,1,0,buy-a\n"+\
            f"sell,{ts(60)},20005,2,MNQZ26,1,0,sell-a\n"
        data={"trade_id":tid,"csv":csv,"source":"test_export","scope":"one_trade",
              "mapping":{k:k for k in ("side","timestamp","price","quantity","contract",
                                       "commission","fees","execution_id")}}
        before=w.csv(data)
        assert before["counts"]["new"]==2 and before["committed"] is False
        assert "csv" not in json.dumps(before).lower()
        done=w.csv(data,commit=True)
        assert done["counts"]["imported"]==2 and done["committed"]
        repeated=w.csv(data,commit=True)
        assert repeated["counts"]["duplicate"]==2
        assert Decimal(w.state("replay")["trades"][0]["metrics"]["net_realized_usd"])==18
        payload=json.dumps(w.state("replay"))
        assert "buy-a" not in payload and "sell-a" not in payload
        assert "file_sha256" not in payload and '"raw":' not in payload
        bad=dict(data,csv=csv.replace("20005","20005.10"))
        rejected=w.csv(bad,commit=True)
        assert rejected["errors"] and not rejected["committed"]
        assert len(w.state("replay")["trades"][0]["fills"])==2


def test_journal_persists_clean_reopen(tmp_path):
    tid=None
    with Workbench(tmp_path) as w:
        tid=w.create({"category":"replay","direction":"short"})["trade_id"]
        fill(w,tid,"sell",20000,1,0,0,0)
        w.note({"trade_id":tid,"text":"Felt rushed","observations":["entered_too_early"]})
        assert w.state("replay")["persistence"]=="local"
    with Workbench(tmp_path) as w:
        state=w.state("replay")
        assert state["trades"][0]["trade_id"]==tid
        assert state["trades"][0]["notes"][0]["text"]=="Felt rushed"
        assert state["report"]["summary"]["open_count"]==1


def test_synthetic_replay_uses_existing_causal_practice_engine():
    with Workbench() as w:
        sid=populate(w.storage)
        assert w.replay_sessions()[0]["session_id"]==sid
        v=w.start_replay(sid,start=T,commission=".25",fees=".10")
        assert v["analysis"] is None and v["mode"]=="blind"
        assert v["practice"]["trade"] is None
        w.replay_action({"action":"plan","direction":"long","entry":20004,
                         "stop":19990,"size":3,"targets":[
                             {"price":20010,"quantity":1},{"price":20020,"quantity":2}]})
        w.replay_action({"action":"order","size":3,"kind":"market","reasoning":"practice"})
        w.replay_action({"action":"step"})
        v=w.replay_action({"action":"step"})
        assert v["practice"]["trade"]["metrics"]["entry_quantity"]>=1
        assert v["practice"]["trade"]["category"]=="replay"
        assert w.state("actual")["trades"]==[]
        attempt=v["practice"]["attempt_id"]
        w.resume_replay(attempt)
        assert w._practice_view()["practice"]["attempt_id"]==attempt
        w.replay_action({"action":"reset"})
        assert w._practice_view()["practice"] is None
        assert w._practice_view()["analysis"] is None


def test_manual_stop_review_and_private_fill_response():
    with Workbench() as w:
        t=actual(w,planned_at=ts(-2),planned_entry=20000,
                 planned_stop=19980,planned_quantity=2)
        entered=fill(w,t,"buy",20000,2,0,0,0)
        assert "provenance" not in json.dumps(entered)
        w.stop({"trade_id":t,"changed_at":ts(2),"stop":19990,
                "reason":"user changed management"})
        w.note({"trade_id":t,"text":"Reviewed entry and exit",
                "observations":["followed_plan"]})
        result=w.state("actual")
        assert result["trades"][0]["notes"][0]["text"]=="Reviewed entry and exit"
        assert result["report"]["summary"]["execution_consistency"]["stop_adjustment_count"]==1
        assert "raw" not in json.dumps(result["trades"])
        assert "provenance" not in json.dumps(result["trades"])


def test_server_rejects_wrong_host_and_origin_and_reports_safe_health():
    with Workbench() as w:
        server=ThreadingHTTPServer(("127.0.0.1",PORT),handler_for(w))
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            conn=HTTPConnection("127.0.0.1",PORT,timeout=5)
            conn.request("GET","/api/health")
            r=conn.getresponse()
            data=json.loads(r.read())
            assert r.status==200 and data["provider_enabled"] is False
            assert data["orders_enabled"] is False
            conn.close()
            conn=HTTPConnection("127.0.0.1",PORT,timeout=5)
            conn.request("POST","/api/journal/create",body="{}",headers={
                "Content-Type":"application/json","Origin":"https://evil.example"})
            r=conn.getresponse()
            assert r.status==403
            r.read()
            conn.close()
            conn=HTTPConnection("127.0.0.1",PORT,timeout=5)
            conn.request("GET","/api/state?category=replay",headers={"Host":"remote.example"})
            r=conn.getresponse()
            assert r.status==403
            r.read()
            conn.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
