"""Real component orchestration, synthetic observations only."""
from copy import deepcopy
from datetime import timedelta
import json
import os
from pathlib import Path
import time

import pytest
from src.live_first_runtime import Orchestrator,Publication,aggregate
from src.live_first_sources import Synthetic,Mock
from src.live_contracts import TIMEFRAMES,validate_snapshot,validate_candle,utc

def test_runtime_session():
    source=Synthetic()
    runtime=Orchestrator(approved_gaps=source.gaps)
    evidence=[]
    def record(v,start):
        s=v["bundle"]["snapshot"]
        # Read required timing from the same atomic envelope as the snapshot.
        elapsed=v["display"]["contextual_processing_ms"]
        assert 0 <= elapsed < float("inf")
        evidence.append(dict(id=s["snapshot_id"],as_of=s["as_of_utc"],state=s["setup_state"],
            scenarios=[s["preferred_scenario"],s["alternative_scenario"]],
            pmh=next((x for x in s["levels"] if x["id"]=="session:pmh"),None),
            provisional=s["provisional_candle"] is not None,
            snr={tf:s["timeframes"][tf]["snr"]["value"] for tf in TIMEFRAMES},
            processing_seconds=time.perf_counter()-start,
            contextual_processing_ms=elapsed))
    def step():
        source.step()
        start=time.perf_counter()
        runtime.consume(source.view())
        v=runtime.publication.get()
        assert v.get("bundle"), (v,runtime.last_error)
        b=v["bundle"]; s=b["snapshot"]
        validate_snapshot(s,expected_namespace="synthetic",expected_analysis_origin="engine_reconstructed")
        assert s["feed"]["freshness"]=="fresh", s["warnings"]
        assert s["setup_state"]!="NO ANALYSIS"
        assert all(s["timeframes"][tf]["snr"]["value"] is not None for tf in TIMEFRAMES)
        assert all(s["timeframes"][tf]["snr"]["completed"] for tf in TIMEFRAMES)
        assert b["snapshot"]==runtime.engine.history[-1]
        for tf,bars in b["candles"].items():
            for c in bars: validate_candle(c,s["instrument"],s["as_of_utc"])
        record(v,start)
        return b
    first=step()
    # Continue minute-by-minute across 09:25 and 09:28, and through the open.
    while source.now.astimezone(__import__("zoneinfo").ZoneInfo("America/New_York")).strftime("%H:%M")<"09:31":
        # At 30 seconds the preview is display-only. This test checks every
        # completed minute but avoids repeated full-prefix preview recomputation.
        source.step()
        if source.now.second==30: continue
        # step() above already advanced; use the current view once.
        start=time.perf_counter(); runtime.consume(source.view())
        v=runtime.publication.get()
        assert v.get("bundle"),(v,runtime.last_error)
        s=v["bundle"]["snapshot"]
        assert s["feed"]["freshness"]=="fresh",s["warnings"]
        assert all(s["timeframes"][tf]["snr"]["value"] is not None for tf in TIMEFRAMES)
        record(v,start)
    assert first["snapshot"]["provisional_candle"] is not None
    assert all(e["pmh"] is not None for e in evidence)
    assert {utc(e["as_of"],"test").astimezone(__import__("zoneinfo").ZoneInfo("America/New_York")).strftime("%H:%M") for e in evidence}>={"09:25","09:28","09:30","09:31"}
    old=runtime.engine.dataset_id
    broken=source.view(); broken["feed"]=dict(broken["feed"],freshness="stale",connection="disconnected",reason="test_interruption")
    runtime.consume(broken)
    assert runtime.publication.get()["bundle"] is None
    source.step(); source.step()
    runtime.consume(source.view())
    v=runtime.publication.get()
    assert v.get("bundle"),(v,runtime.last_error)
    assert v["bundle"]["snapshot"]["provenance"]["dataset_id"]!=old
    wrong=source.view(); wrong["completed"]=deepcopy(wrong["completed"])
    wrong["completed"][-1]["instrument"]["contract_id"]="SYNTH:MNQ:2027-03"
    runtime.consume(wrong)
    assert runtime.publication.get()["bundle"] is None
    runtime.close(); source.close()
    assert runtime.publication.get()["status"]=="stopped"
    # Construct the evidence and trace even without the CI artifact setting,
    # so ordinary pytest covers the hosted serialization path as well.
    serialized=json.dumps(evidence,indent=2,allow_nan=False)
    traces=[json.dumps(dict(as_of=e["as_of"],state=e["state"],scenario_states=[p["state"] if p else None for p in e["scenarios"]],snr=e["snr"],seconds=round(e["processing_seconds"],3),contextual_processing_ms=e["contextual_processing_ms"]),allow_nan=False) for e in evidence]
    assert len(traces)==len(evidence)>1
    if os.environ.get("INTEGRATION_EVIDENCE"):
        Path(os.environ["INTEGRATION_EVIDENCE"]).write_text(serialized)
        for trace in traces:
            print("INTEGRATION_TRACE",trace)

def test_mock_connectivity_rest_authority_and_recovery():
    source=Mock()
    try:
        source.step(); source.step()
        v=source.view()
        assert v["feed"]["freshness"]=="fresh",v["feed"]
        assert v["completed"][-1]["completed"] and v["completed"][-1]["instrument"]["data_source"]=="projectx_history"
        assert v["provisional"] is not None and v["provisional"]["volume"] is None
        runtime=Orchestrator("mock",approved_gaps=source.gaps)
        runtime.consume(v)
        state=runtime.publication.get()
        assert state.get("bundle"),(state,runtime.last_error)
        assert state["mode"]=="mock"
        source.interrupted=True; source.step()
        runtime.consume(source.view())
        assert runtime.publication.get()["bundle"] is None
        source.interrupted=False
        source.step(); source.step()
        assert source.view()["feed"]["freshness"]=="fresh"
        runtime.consume(source.view())
        assert runtime.publication.get().get("bundle"),runtime.publication.get()
        runtime.close()
    finally: source.close()

def test_lease_and_recording_guard():
    p=Publication(lease_seconds=0)
    p.set(dict(mode="synthetic",status="ready",bundle={"test":1}))
    assert p.get()["bundle"] is None
    with pytest.raises(ValueError): Orchestrator("live",recorder=object())

def test_api_no_credentials_and_no_fallback():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient
    from src.live_first_app import create_app
    with pytest.raises(ValueError): create_app("live")
    # No lifespan, test starting state rather than connect to a provider.
    client=TestClient(create_app())
    r=client.get("/api/state")
    assert r.status_code==200 and r.json()["mode"]=="synthetic" and r.json()["bundle"] is None
    assert r.headers["cache-control"]=="no-store"
    assert client.get("/api/health").json()["persistent_recording"] is False


def test_aggregation_receipt_and_closure_validation():
    source=Synthetic(); source.step()
    rows=deepcopy(source.completed[-5:]); t=utc(rows[0]["open_utc"],"test")
    # Pick the preceding aligned five-minute bucket, not the developing tail.
    aligned=[c for c in source.completed if c["open_utc"]>= (t-timedelta(minutes=10)).isoformat()]
    start=next(i for i,c in enumerate(aligned) if utc(c["open_utc"],"test").minute%5==0)
    rows=deepcopy(aligned[start:start+5]); assert len(rows)==5
    late=utc(rows[-1]["close_utc"],"test")+timedelta(seconds=20)
    rows[0]["received_at_utc"]=late.isoformat()
    frames,_,_=aggregate(rows,None,rows[0]["instrument"],late.isoformat(),())
    assert frames["5m"][0]["received_at_utc"]==late.isoformat()
    assert frames["5m"][0]["completed"]
    with pytest.raises(Exception): aggregate(rows,None,rows[0]["instrument"],(late-timedelta(seconds=1)).isoformat(),())
    with pytest.raises(ValueError,match="unclassified_base_gap"): aggregate(rows[:1]+rows[2:],None,rows[0]["instrument"],late.isoformat(),())

def test_live_calendar_normalization_without_credentials():
    pytest.importorskip("fastapi")
    from src.live_first_app import create_app
    create_app("live",subscription="sim",gaps=[["2026-12-10T22:00:00+00:00","2026-12-10T23:00:00+00:00"]])
    with pytest.raises(ValueError): create_app("live",subscription="sim",gaps=[["2026-12-10T23:00:00+00:00","2026-12-10T22:00:00+00:00"]])


def test_readiness_gate_states():
    from src.live_first_runtime import readiness, SNR_REQUIRED_BARS
    ok=lambda tf:dict(timeframe=tf,availability="available",value=0.5)
    snr={tf:ok(tf) for tf in TIMEFRAMES}; snr["4h"]=dict(timeframe="4h",availability="warmup",value=None)
    frames={tf:[0]*(SNR_REQUIRED_BARS if tf!="4h" else 5) for tf in TIMEFRAMES}
    fresh=dict(connection="connected",freshness="fresh")
    out=readiness(snr,frames,fresh,ready=False)
    assert SNR_REQUIRED_BARS==15
    assert out["analysis_gate"]==dict(state="warming_up",not_ready=["4h"])
    assert out["warmup"]["4h"]==dict(availability="warmup",completed_bars=5,required_bars=15)
    assert readiness(snr,frames,dict(fresh,freshness="stale"),ready=False)["analysis_gate"]["state"]=="feed_unhealthy"
    assert readiness({tf:ok(tf) for tf in TIMEFRAMES},frames,fresh,ready=True)["analysis_gate"]==dict(state="ready",not_ready=[])


def test_rollover_start_is_live_only_and_complete(tmp_path):
    from src.live_first_app import create_app, load_rollover_start
    record=dict(contract_id="CON.F.US.MNQ.H27",history_start_utc="2026-12-13T23:00:00+00:00",feed_minimum_bars=15)
    with pytest.raises(ValueError):
        create_app("synthetic",rollover_start=record)
    path=tmp_path/"r.json"
    for bad in (dict(record,feed_minimum_bars=0),{k:v for k,v in record.items() if k!="contract_id"}):
        path.write_text(json.dumps(bad))
        with pytest.raises(ValueError):
            load_rollover_start(path)
    path.write_text(json.dumps(record))
    assert load_rollover_start(path)==record
    shipped=load_rollover_start(Path(__file__).resolve().parents[1]/"config"/"live_rollover_start.MNQH27.json")
    assert shipped["contract_id"]=="CON.F.US.MNQ.H27" and shipped["history_start_utc"]=="2026-12-13T23:00:00+00:00"


def test_shipped_closures_are_scheduled_cme_halts_only():
    from zoneinfo import ZoneInfo
    from datetime import datetime
    et=ZoneInfo("America/New_York")
    gaps=json.loads((Path(__file__).resolve().parents[1]/"config"/"live_approved_closures.2026-12-14_to_2026-12-23.json").read_text())
    assert gaps
    for a,b in gaps:
        a,b=(datetime.fromisoformat(x).astimezone(et) for x in (a,b))
        assert (a.hour,a.minute,b.hour,b.minute)==(17,0,18,0)
        assert (a.date()==b.date() and a.weekday()<=3) or (a.weekday()==4 and b.weekday()==6 and (b-a).days==2)

def test_display_state_is_published_beside_the_recorded_bundle():
    """Warmup/gate/provider-feed state is display-only: it is published as a sibling
    of the bundle, so the published bundle stays exactly the recorded bundle."""
    class Recorder:
        def __init__(self): self.published=[]
        def publish(self,bundle): self.published.append(bundle)
        def close(self): pass
    source=Synthetic(); recorder=Recorder()
    runtime=Orchestrator(approved_gaps=source.gaps,recorder=recorder,publication=Publication(lease_seconds=600))
    try:
        source.step(); runtime.consume(source.view())
        state=runtime.publication.get()
        assert state["bundle"],(state,runtime.last_error)
        display_keys={"warmup","warmup_snr","analysis_gate","provider_feed","contextual_levels","contextual_processing_ms"}
        assert set(state["display"])==display_keys
        assert not display_keys & set(state["bundle"])
        assert recorder.published[-1]==state["bundle"]
    finally:
        runtime.close(); source.close()
