"""Synthetic-only session ledger and causal retrieval regression tests."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from src.live_contracts import CONTRACT_TYPE, SCHEMA_VERSION, ContractError, digest
from src.session_storage import SessionStorage, RecordingError
from tests.fixtures.live_first.generate import candle, instrument, unavailable_snr

FIXTURES = Path(__file__).parent / "fixtures" / "live_first"
T = "2026-12-10T14:28:00+00:00"

def later(seconds, t=T):
    return (datetime.fromisoformat(t)+timedelta(seconds=seconds)).isoformat()

def ready():
    return json.loads((FIXTURES/"ready.json").read_text(encoding="utf-8"))

def revised(s):
    v = deepcopy(s)
    v.update(snapshot_id=s["snapshot_id"]+":revision", sequence=s["sequence"]+1,
             revision=s["revision"]+1, supersedes_id=s["snapshot_id"],
             analysis_at_utc=later(5,s["analysis_at_utc"]))
    v["warnings"].append("synthetic late correction")
    return v

def event(sid, inst, n, kind, details, *, at=T, ref=None, related=None, trade=None,
          origin="synthetic", occurred=None, event_id=None):
    return dict(contract_type=CONTRACT_TYPE,schema_version=SCHEMA_VERSION,
                event_id=event_id or f"{sid}:event:{n}",session_id=sid,sequence=n,
                kind=kind,occurred_at_utc=occurred or at,available_at_utc=at,
                instrument=inst,origin=origin,snapshot_id=ref,related_event_id=related,
                trade_id=trade,details=details)

def bundle(s):
    return dict(snapshot=s,candles={"1m":[s["last_completed_candle"]]},
                provisional_snr={"1m":unavailable_snr("1m")},snr_alignment="unavailable",
                processing_ms=0.5)

def open_synthetic(store, sid="bars", inst=None, at=later(-120)):
    store.start_session(sid,inst or instrument(),"2026-12-10",at)
    return sid

def fill():
    return dict(side="buy",quantity=2,price=20000,fees_usd=None,reason="synthetic test",fill_id="test-fill")

def test_initialization_and_reopen(tmp_path):
    with SessionStorage(tmp_path) as store:
        assert store.sessions_at(T)==[]
        assert store._db.execute("PRAGMA user_version").fetchone()[0]==1
    with SessionStorage(tmp_path) as store:
        assert store.sessions_at(T)==[]

def test_single_writer(tmp_path):
    with SessionStorage(tmp_path):
        with pytest.raises(RecordingError, match="another recorder"):
            SessionStorage(tmp_path)

def test_bundle_roundtrip_and_duplicate(tmp_path):
    s=ready(); b=bundle(s); sid=s["session_id"]
    with SessionStorage(tmp_path) as store:
        store.publish(b)
        store.publish(deepcopy(b))
        assert store.bundle_at(sid,T)==b
        assert store.verify(sid)=={"events":2,"snapshots":1}
        assert store.candles_at(sid,T)==[s["last_completed_candle"]]
        assert store.sessions_at(later(-1))==[]
        assert store.latest_snapshot_at(sid,later(-1)) is None
        read=store.latest_snapshot_at(sid,T); read["warnings"].append("mutation")
        assert store.latest_snapshot_at(sid,T)==s
        bad=deepcopy(b); bad["processing_ms"]=3
        with pytest.raises(RecordingError,match="conflicting bundle"):
            store.publish(bad)
        assert store.verify(sid)=={"events":2,"snapshots":1}

def test_snapshot_revision_publication_and_sequence(tmp_path):
    s=ready(); v=revised(s); sid=s["session_id"]
    with SessionStorage(tmp_path) as store:
        store.append_snapshot(s)
        store.append_snapshot(v)
        assert store.snapshots_at(sid,T)==[s]
        assert store.snapshots_at(sid,later(5))==[s,v]
        assert store.latest_snapshot_at(sid,later(5),through_sequence=1)==s
        assert store.latest_snapshot_at(sid,later(5))==v
        conflict=deepcopy(s); conflict["warnings"].append("overwrite")
        with pytest.raises(RecordingError,match="conflicting snapshot"):
            store.append_snapshot(conflict)
        fork=revised(s); fork["snapshot_id"]="fork"; fork["sequence"]+=1
        with pytest.raises(RecordingError,match="revision"):
            store.append_snapshot(fork)
        assert store.verify(sid)=={"events":2,"snapshots":2}

def test_digest_and_sql_immutability(tmp_path):
    s=ready()
    with SessionStorage(tmp_path) as store:
        store.append_snapshot(s)
        with pytest.raises(sqlite3.IntegrityError,match="immutable"):
            store._db.execute("UPDATE snapshots SET digest='broken'")
        with pytest.raises(sqlite3.IntegrityError,match="immutable"):
            store._db.execute("INSERT OR REPLACE INTO snapshots SELECT * FROM snapshots")
        # Simulate an external/offline tamperer, not a supported API.
        store._db.execute("DROP TRIGGER immutable_snapshots_update")
        store._db.execute("UPDATE snapshots SET digest='broken'")
        with pytest.raises(RecordingError,match="integrity"):
            store.recovery_state(s["session_id"])

def test_atomic_rollback_invalid_bundle(tmp_path):
    s=ready(); b=bundle(s); b["candles"]["4h"]=[s["last_completed_candle"]]
    with SessionStorage(tmp_path) as store:
        with pytest.raises(RecordingError,match="timeframe"):
            store.publish(b)
        assert store.sessions_at(T)==[]
        store.publish(bundle(s))
        assert store.verify(s["session_id"])=={"events":2,"snapshots":1}

def test_event_order_and_idempotence(tmp_path):
    with SessionStorage(tmp_path) as store:
        sid=open_synthetic(store); i=instrument()
        e=event(sid,i,1,"feed",{"message":"feed interrupted"})
        store.append_event(e); store.append_event(e)
        with pytest.raises(RecordingError,match="conflicting event"):
            store.append_event({**e,"details":{"message":"changed"}})
        with pytest.raises(RecordingError,match="nonmonotonic"):
            store.append_event(event(sid,i,2,"feed",{"message":"late"},at=later(-1)))
        with pytest.raises(RecordingError,match="future event"):
            store.append_event(event(sid,i,2,"feed",{"message":"recovered"},related="unknown"))
        store.append_event(event(sid,i,2,"feed",{"message":"recovered"},at=later(1),related=e["event_id"]))
        assert len(store.events_at(sid,T))==1
        assert len(store.events_at(sid,later(1)))==2

def test_candle_revisions_and_no_lookahead(tmp_path):
    start=datetime.fromisoformat(later(-60))
    p=candle(start,80000,80004,completed=False)
    final=candle(start,80000,80008)
    corrected=candle(start,80000,80012,received=datetime.fromisoformat(later(10)))
    with SessionStorage(tmp_path) as store:
        sid=open_synthetic(store)
        a=store.append_candle(sid,p,available_at_utc=p["received_at_utc"])
        b=store.append_candle(sid,final,available_at_utc=T)
        c=store.append_candle(sid,corrected,available_at_utc=later(10))
        assert store.append_candle(sid,final,available_at_utc=T)==b
        assert store.candles_at(sid,later(-30))==[p]
        assert store.candles_at(sid,T)==[final]
        assert store.candles_at(sid,later(10))==[corrected]
        assert store.candles_at(sid,later(10),through_sequence=2)==[final]
        events=store.candles_at(sid,later(10),revisions=True)
        assert [e["event_id"] for e in events]==[a,b,c]
        assert [e["related_event_id"] for e in events]==[None,a,b]
        bad=deepcopy(corrected); bad["received_at_utc"]=later(20); bad["available_at_utc"]=later(20)
        with pytest.raises(ContractError):
            store.append_candle(sid,bad,available_at_utc=later(15))

def test_no_fabricated_missing_bars(tmp_path):
    with SessionStorage(tmp_path) as store:
        sid=open_synthetic(store)
        for t in (later(-120),later(0)):
            c=candle(datetime.fromisoformat(t),80000,80004)
            store.append_candle(sid,c,available_at_utc=c["received_at_utc"])
        assert len(store.candles_at(sid,later(60)))==2
        assert store.latest_snapshot_at(sid,later(60)) is None

def test_rollover_and_session_isolation(tmp_path):
    i=instrument(); j=instrument("2027-03")
    with SessionStorage(tmp_path) as store:
        a=open_synthetic(store,"old",i); b=open_synthetic(store,"new",j,at=later(1))
        e=event(a,i,1,"rollover",{"next_instrument":j})
        store.append_event(e); store.append_event(e)
        assert store.events_at(b,later(10))==[]
        assert len(store.sessions_at(T))==1
        with pytest.raises(RecordingError,match="session closed"):
            store.append_event(event(a,i,2,"feed",{"message":"closed"},at=later(1)))
        c=candle(datetime.fromisoformat(T),80000,80004,inst=i)
        with pytest.raises(ContractError):
            store.append_candle(b,c,available_at_utc=later(60))
        with pytest.raises(RecordingError,match="session/contract"):
            store.start_session(a,j,"2026-12-10",T)

def test_restart_and_interrupted_transaction(tmp_path):
    # Real process exit without close, after one committed bundle and one
    # uncommitted transaction; SQLite must recover only the committed state.
    script = """
import os,sys,json
from src.session_storage import SessionStorage
from pathlib import Path
s=json.loads(Path('tests/fixtures/live_first/ready.json').read_text(encoding='utf-8'))
store=SessionStorage(sys.argv[1])
store.append_snapshot(s)
store._db.execute('BEGIN IMMEDIATE')
store._db.execute('INSERT INTO gaps(session_id,after_sequence,last_known,detected,reason) VALUES(?,?,?,?,?)',
    (s['session_id'],1,s['analysis_at_utc'],s['analysis_at_utc'],'UNCOMMITTED'))
os._exit(0)
"""
    subprocess.run([sys.executable,"-c",script,str(tmp_path)],check=True)
    s=ready(); sid=s["session_id"]
    with SessionStorage(tmp_path,recovery_at_utc=later(10)) as store:
        state=store.recovery_state(sid)
        assert state["last_event_sequence"]==1
        assert state["last_snapshot_id"]==s["snapshot_id"]
        assert state["strategy_state_restored"] is False
        assert [g["reason"] for g in state["gaps"]]==["unclean_recorder_shutdown"]
        assert store.gaps_at(sid,T)==[]
        assert len(store.gaps_at(sid,later(10)))==1
        store.append_snapshot(s)
        assert store.verify(sid)=={"events":1,"snapshots":1}
        with pytest.raises(RecordingError,match="predates detected"):
            store.append_snapshot(revised(s))
        v=revised(s); v["analysis_at_utc"]=later(15)
        store.append_snapshot(v)
    with SessionStorage(tmp_path,recovery_at_utc=later(20)) as store:
        assert len(store.recovery_state(sid)["gaps"])==1

def test_manual_fill_requires_explicit_non_synthetic_permission(tmp_path):
    # Fabricated provider-shaped identity, never retrieved from a provider.
    i={**instrument(),"contract_id":"CON.F.US.MNQ.TEST","data_source":"projectx_live",
       "metadata_verified":True}
    with SessionStorage(tmp_path/"disabled") as store:
        with pytest.raises(RecordingError,match="disabled"):
            store.start_session("mock-actual",i,"2026-12-10",T)
    with SessionStorage(tmp_path/"enabled",retention_approval="SYNTHETIC TEST ONLY") as store:
        sid=open_synthetic(store,"mock-actual",i)
        a=event(sid,i,1,"manual_fill",fill(),trade="actual",origin="manual_actual")
        b=event(sid,i,2,"practice_trade",fill(),trade="practice",origin="practice")
        store.append_event(a); store.append_event(b)
        assert store.trades_at(sid,T,practice=False)==[a]
        assert store.trades_at(sid,T,practice=True)==[b]
        with pytest.raises(RecordingError,match="crosses"):
            store.append_event(event(sid,i,3,"practice_trade",fill(),trade="actual",origin="practice"))
        with pytest.raises(RecordingError,match="duplicate fill"):
            store.append_event(event(sid,i,3,"manual_fill",fill(),trade="another",origin="manual_actual"))

def test_no_synthetic_actual_execution(tmp_path):
    with SessionStorage(tmp_path) as store:
        sid=open_synthetic(store)
        with pytest.raises(ContractError):
            store.append_event(event(sid,instrument(),1,"manual_fill",fill(),trade="actual",
                                     origin="manual_actual"))
        assert store.trades_at(sid,T,practice=False)==[]

def test_future_plan_and_coach_links(tmp_path):
    s=ready(); sid=s["session_id"]; i=s["instrument"]
    with SessionStorage(tmp_path) as store:
        store.append_snapshot(s)
        with pytest.raises(RecordingError,match="future snapshot"):
            store.append_event(event(sid,i,2,"practice_trade",fill(),trade="p",origin="practice",
                                    at=later(1),occurred=later(-1),ref=s["snapshot_id"]))
        with pytest.raises(RecordingError,match="future snapshot"):
            store.append_event(event(sid,i,2,"coach_review",
                {"message":"review","evidence_snapshot_ids":["unknown"],"evidence_event_ids":[]},at=later(1)))
        store.append_event(event(sid,i,2,"practice_trade",fill(),trade="p",origin="practice",ref=s["snapshot_id"]))
        assert len(store.trades_at(sid,T,practice=True))==1
        assert store.trades_at(sid,T,practice=False)==[]

def test_parquet_cutoff_and_idempotence(tmp_path):
    import pyarrow.parquet as pq
    s=ready(); sid=s["session_id"]
    with SessionStorage(tmp_path) as store:
        store.publish(bundle(s))
        path=store.export_candles_parquet(sid,T)
        assert path==store.export_candles_parquet(sid,T)
        rows=pq.read_table(path).to_pylist()
        assert len(rows)==1
        assert json.loads(rows[0]["candle_json"])==s["last_completed_candle"]
        assert pq.read_table(store.export_candles_parquet(sid,later(-1))).num_rows==0

def test_explicit_end_and_future_end_hidden(tmp_path):
    with SessionStorage(tmp_path) as store:
        sid=open_synthetic(store)
        end=store.end_session(sid,later(1))
        assert store.end_session(sid,later(1))==end
        assert store.events_at(sid,T)==[]
        assert store.events_at(sid,later(1))[0]["details"]["message"]=="session_end"

def test_snapshot_event_digest_mismatch_rolls_back(tmp_path):
    s=ready(); sid=s["session_id"]
    with SessionStorage(tmp_path) as store:
        e=event(sid,s["instrument"],1,"snapshot",{"snapshot_digest":"0"*64},ref=s["snapshot_id"])
        with pytest.raises(RecordingError,match="snapshot event mismatch"):
            store.append_snapshot(s,e)
        assert store.sessions_at(T)==[]
        e["details"]["snapshot_digest"]=digest(s)
        store.append_snapshot(s,e)
        assert store.verify(sid)=={"events":1,"snapshots":1}

def test_explicit_gap_is_not_backdated_and_deduplicates(tmp_path):
    with SessionStorage(tmp_path) as store:
        sid=open_synthetic(store)
        ref=store.record_gap(sid,start_utc=T,detected_utc=later(10),reason="feed lost")
        assert store.record_gap(sid,start_utc=T,detected_utc=later(10),reason="feed lost")==ref
        assert store.events_at(sid,T)==[]
        events=store.events_at(sid,later(10))
        assert len(events)==1 and json.loads(events[0]["details"]["message"])["type"]=="recording_gap"
        assert store.candles_at(sid,later(10))==[]

def test_all_six_timeframes_and_analysis_lifecycle_preserved(tmp_path):
    from tests.fixtures.live_first.generate import history, session_snapshots
    states=session_snapshots("bullish_reversal",history("bullish_reversal"))
    with SessionStorage(tmp_path) as store:
        for s in states:
            store.append_snapshot(s)
        sid=states[0]["session_id"]
        for k,s in enumerate(states):
            assert store.snapshots_at(sid,s["analysis_at_utc"])==states[:k+1]
        assert set(states[-1]["timeframes"])=={"1m","5m","15m","30m","1h","4h"}
        assert store.verify(sid)=={"events":len(states),"snapshots":len(states)}

def test_snapshot_retry_cannot_append_unrelated_event(tmp_path):
    s=ready(); sid=s["session_id"]
    with SessionStorage(tmp_path) as store:
        store.append_snapshot(s)
        e=event(sid,s["instrument"],2,"feed",{"message":"not a snapshot"})
        with pytest.raises(RecordingError,match="snapshot event mismatch"):
            store.append_snapshot(s,e)
        assert store.verify(sid)=={"events":1,"snapshots":1}

def test_reconstructed_plan_is_not_actual_decision_evidence(tmp_path):
    s=ready()
    i={**instrument(),"contract_id":"CON.F.US.MNQ.TEST","data_source":"projectx_history",
       "metadata_verified":True}
    s["instrument"]=i
    s["last_completed_candle"]["instrument"]=i
    s["provenance"]["analysis_origin"]="engine_reconstructed"
    sid=s["session_id"]
    with SessionStorage(tmp_path,retention_approval="SYNTHETIC TEST ONLY") as store:
        store.append_snapshot(s)
        assert store.events_at(sid,T)[0]["origin"]=="reconstructed"
        with pytest.raises(RecordingError,match="cannot be reconstructed"):
            store.append_event(event(sid,i,2,"manual_fill",fill(),ref=s["snapshot_id"],
                                     trade="actual",origin="manual_actual",at=later(1)))
        with pytest.raises(RecordingError,match="origin mismatch"):
            store.append_event(event(sid,i,2,"feed",{"message":"incorrect source"},
                                     origin="recorded",at=later(1)))
        store.append_event(event(sid,i,2,"practice_trade",fill(),ref=s["snapshot_id"],
                                 trade="practice",origin="practice",at=later(1)))
        assert store.trades_at(sid,later(1),practice=False)==[]
