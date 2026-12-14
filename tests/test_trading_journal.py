"""All executions and market records are fabricated test data."""
from copy import deepcopy
from decimal import Decimal
import sqlite3

import pytest

from src.journal_csv import import_csv, preview_csv, normalize_timestamp
from src.trading_journal import TradingJournal, JournalError
from src.session_storage import SessionStorage
from tests.test_session_storage import ready, revised, later, T


def actual_instrument():
    # Fixture identity, no actual provider contract lookup or trading activity.
    return {**ready()["instrument"],"contract_id":"CON.F.US.MNQ.TEST",
            "data_source":"recorded","metadata_verified":True}


def create(j, direction="long", category="actual", **kw):
    i = actual_instrument() if category == "actual" else ready()["instrument"]
    return j.create(category=category,instrument=i,direction=direction,**kw)


def add(j,t,side,q,p,secs=0,**kw):
    return j.add_fill(t,side=side,quantity=q,price=p,executed_at=later(secs),**kw)


def d(m,key):
    return Decimal(m[key])


@pytest.mark.parametrize("direction,entry,exit,stop,target",[
    ("long","buy","sell",19980,20030),("short","sell","buy",20020,19970)])
def test_pnl_risk_fees(tmp_path,direction,entry,exit,stop,target):
    with SessionStorage(tmp_path) as store:
        j=TradingJournal(store)
        t=create(j,direction,planned_at=later(-2),planned_entry=20000,
                 planned_stop=stop,planned_quantity=4,planned_targets=[target])
        add(j,t,entry,4,20000,commission="1.20",fees="0.80")
        add(j,t,exit,4,target,60,commission="1.20",fees="0.80")
        m=j.get(t)["metrics"]
        assert d(m,"gross_realized_usd")==240
        assert d(m,"net_realized_usd")==236
        assert d(m,"realized_points")==30
        assert d(m,"initial_planned_risk_usd")==160
        assert d(m,"actual_opening_risk_at_original_stop_usd")==160
        assert d(m,"realized_gross_r")==Decimal("1.5")
        assert m["holding_seconds"]==60 and m["peak_position_quantity"]==4


def test_scale_in_out_fifo_and_missing_fees(tmp_path):
    with SessionStorage(tmp_path) as store:
        j=TradingJournal(store)
        t=create(j,planned_at=later(-1),planned_entry=20000,planned_stop=19980,planned_quantity=4)
        add(j,t,"buy",2,20000,commission=2,fees=0)
        add(j,t,"buy",2,20010,1,commission=2,fees=0)
        add(j,t,"sell",1,20020,2,commission=1,fees=0)
        m=j.get(t)["metrics"]
        assert d(m,"gross_realized_usd")==40
        assert d(m,"net_realized_usd")==38
        assert d(m,"weighted_entry_price")==20005
        assert d(m,"actual_opening_risk_at_original_stop_usd")==200
        assert m["open_quantity"]==3 and m["holding_seconds"] is None
        add(j,t,"buy",1,20012,3)
        add(j,t,"sell",4,20030,4,commission=4,fees=0)
        m=j.get(t)["metrics"]
        assert d(m,"gross_realized_usd")==216
        assert d(m,"weighted_entry_price")==Decimal("20006.4")
        assert d(m,"weighted_exit_price")==20028
        assert d(m,"realized_points")==Decimal("21.6")
        assert m["net_realized_usd"] is None and m["total_execution_costs_usd"] is None
        assert m["entry_quantity"]==5 and m["peak_position_quantity"]==4


def test_missing_plan_and_fee_not_zero(tmp_path):
    with SessionStorage(tmp_path) as store:
        j=TradingJournal(store)
        t=create(j)
        f=add(j,t,"buy",1,20000,commission=0)
        add(j,t,"sell",1,19999.75,1,commission=0,fees=0)
        x=j.get(t)
        m=x["metrics"]
        assert d(m,"gross_realized_usd")==Decimal("-.50")
        assert m["net_realized_usd"] is None and m["realized_gross_r"] is None
        assert m["initial_planned_risk_usd"] is None
        assert x["decisions"][f]["status"]=="unavailable"


@pytest.mark.parametrize("side,q,price,secs",[
    ("sell",2,20000,1),("buy",0,20000,1),("buy",1,20000.1,1),
    ("buy",1,20000,-1),("buy",1,"NaN",1),("buy",True,20000,1)])
def test_invalid_sequences_rollback(tmp_path,side,q,price,secs):
    with SessionStorage(tmp_path) as store:
        j=TradingJournal(store)
        t=create(j)
        add(j,t,"buy",1,20000)
        with pytest.raises(JournalError):
            add(j,t,side,q,price,secs)
        assert len(j.get(t)["fills"])==1


def test_flat_and_category_isolation(tmp_path):
    with SessionStorage(tmp_path) as store:
        j=TradingJournal(store)
        t=create(j)
        p=create(j,category="replay")
        h=create(j,category="hypothetical")
        add(j,t,"buy",1,20000)
        add(j,t,"sell",1,20001,1)
        with pytest.raises(JournalError,match="flat"):
            add(j,t,"buy",1,20000,2)
        with pytest.raises(JournalError,match="hypothetical"):
            add(j,h,"buy",1,20000)
        add(j,p,"buy",2,20000)
        assert [x["trade_id"] for x in j.list(category="actual")]==[t]
        assert [x["trade_id"] for x in j.list(category="replay")]==[p]
        assert [x["trade_id"] for x in j.list(category="hypothetical")]==[h]
        with pytest.raises(JournalError):
            j.create(category="actual",instrument=ready()["instrument"],direction="long")


def test_notes_stop_corrections_restart_same_db(tmp_path):
    with SessionStorage(tmp_path) as store:
        s=ready()
        store.append_snapshot(s)
        j=TradingJournal(store)
        t=create(j)
        f=add(j,t,"buy",2,20000)
        j.add_note(t,text="synthetic reflection",observations=["distraction_during_execution"],
                   attachments=["local/example.png"],setup="sweep_retest")
        j.add_stop(t,changed_at=later(1),stop=19990,reason="synthetic")
        add(j,t,"sell",2,20005,2)
        j.correct_fill(t,f,price=20001,correction_reason="synthetic typo")
        assert d(j.get(t)["metrics"],"gross_realized_usd")==16
        assert next(x for x in j.history(t) if x["kind"]=="fill")["data"]["price"]=="20000"
        with pytest.raises(sqlite3.IntegrityError,match="immutable"):
            store._db.execute("DELETE FROM journal_records")
        assert store.verify(s["session_id"])=={"events":1,"snapshots":1}
    with SessionStorage(tmp_path) as store:
        j=TradingJournal(store)
        x=j.get(t)
        assert x["fills"][0]["fill_id"]==f and x["fills"][0]["price"]=="20001"
        assert x["notes"][0]["origin"]=="user_supplied" and len(x["stops"])==1
        assert store._db.execute("PRAGMA user_version").fetchone()[0]==1
        assert len(list(tmp_path.glob("*.sqlite3")))==1


def test_decision_time_snapshot_cutoff_and_revision(tmp_path):
    s=ready(); v=revised(s)
    with SessionStorage(tmp_path) as store:
        store.append_snapshot(s);store.append_snapshot(v)
        j=TradingJournal(store)
        t=create(j,category="replay")
        f=add(j,t,"buy",1,20000,2)
        with pytest.raises(JournalError,match="not available"):
            j.associate(t,decision_id=f,decision_at=later(1),session_id=s["session_id"],
                        snapshot_id=v["snapshot_id"])
        j.associate(t,decision_id=f,decision_at=later(1),session_id=s["session_id"],
                    snapshot_id=s["snapshot_id"])
        assert j.decision_snapshot(t,f)==s
        assert len(j.decision_snapshot(t,f)["timeframes"])==6
        j.correct_fill(t,f,price=20000.25,correction_reason="synthetic correction")
        assert j.decision_snapshot(t,f) is None


@pytest.mark.parametrize("origin",["engine_recorded","engine_reconstructed"])
def test_actual_decision_recorded_only(tmp_path,origin):
    s=ready()
    i=actual_instrument()
    s["instrument"]=i
    s["last_completed_candle"]["instrument"]=i
    s["provenance"]["analysis_origin"]=origin
    # Explicit approval applies ONLY to this fabricated fixture, not provider recording.
    with SessionStorage(tmp_path,retention_approval="SYNTHETIC TEST ONLY") as store:
        store.append_snapshot(s)
        j=TradingJournal(store)
        t=create(j)
        f=add(j,t,"buy",1,20000,1)
        args=dict(decision_id=f,decision_at=T,session_id=s["session_id"],snapshot_id=s["snapshot_id"])
        if origin=="engine_reconstructed":
            with pytest.raises(JournalError,match="reconstructed"):
                j.associate(t,**args)
        else:
            j.associate(t,**args)
            assert j.decision_snapshot(t,f)==s


MAPPING={"side":"Action","timestamp":"When","price":"Px","quantity":"Qty",
         "contract":"Contract","execution_id":"ID","commission":"Comm","fees":"Fee"}
HEADER="Action,When,Px,Qty,Contract,ID,Comm,Fee\n"
ROWS=("BUY,2026-12-10 09:28:00,20000,1,MNQZ26,a,0,0\n"
      "BUY,2026-12-10 09:28:00,20000,1,MNQZ26,b,0,0\n"
      "SELL,2026-12-10 09:29:00,20001,2,MNQZ26,c,1,0\n")
OPTIONS=dict(mapping=MAPPING,source="generic-synthetic",scope="local-test",
             zone="America/New_York",side_mapping={"BUY":"buy","SELL":"sell"})


def test_csv_preview_import_idempotence_and_provenance(tmp_path):
    with SessionStorage(tmp_path) as store:
        j=TradingJournal(store);t=create(j)
        content=(HEADER+ROWS).encode()
        p=preview_csv(j,t,content,**OPTIONS)
        assert not p["errors"] and len(p["rows"])==3
        assert not j.get(t)["fills"]
        p=import_csv(j,t,content,**OPTIONS)
        assert not p["errors"] and all(r["status"]=="imported" for r in p["rows"])
        first=j.get(t)
        assert first["fills"][0]["executed_at"].startswith("2026-12-10T14:28")
        assert first["fills"][0]["provenance"]["raw"]["ID"]=="a"
        assert d(first["metrics"],"gross_realized_usd")==4
        assert d(first["metrics"],"net_realized_usd")==3
        p=import_csv(j,t,content,**OPTIONS)
        assert not p["errors"] and all(r["status"]=="duplicate" for r in p["rows"])
        assert j.get(t)==first
        changed=content.replace(b"20000,1,MNQZ26,a",b"20000.25,1,MNQZ26,a")
        assert import_csv(j,t,changed,**OPTIONS)["errors"]
        assert j.get(t)==first


def test_csv_atomic_bad_row_and_mapping(tmp_path):
    with SessionStorage(tmp_path) as store:
        j=TradingJournal(store);t=create(j)
        bad=(HEADER+ROWS.replace("20001,2","20001,3")).encode()
        assert import_csv(j,t,bad,**OPTIONS)["errors"]
        assert j.get(t)["fills"]==[]
        with pytest.raises(JournalError,match="mapping"):
            preview_csv(j,t,bad,**{**OPTIONS,"mapping":{"side":"Action"}})
        bad=(HEADER+ROWS.replace("MNQZ26","NQZ26")).encode()
        assert preview_csv(j,t,bad,**OPTIONS)["errors"]


def test_csv_without_id_cross_file_collision(tmp_path):
    with SessionStorage(tmp_path) as store:
        j=TradingJournal(store);t=create(j)
        opts={**OPTIONS,"mapping":{k:v for k,v in MAPPING.items() if k!="execution_id"}}
        content=(HEADER+ROWS).encode()
        assert not import_csv(j,t,content,**opts)["errors"]
        assert not import_csv(j,t,content,**opts)["errors"]
        changed=content.replace(b",a,0,0",b",renamed,0,0")
        assert import_csv(j,t,changed,**opts)["errors"]


@pytest.mark.parametrize("timestamp",["2026-11-01 01:30:00","2026-03-08 02:30:00"])
def test_dst_ambiguity(timestamp):
    with pytest.raises(JournalError,match="ambiguous or nonexistent"):
        normalize_timestamp(timestamp,"America/New_York")
