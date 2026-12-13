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
    def step():
        source.step()
        start=time.perf_counter()
        runtime.consume(source.view())
        v=runtime.publication.get()
        assert v.get("bundle"), v
        b=v["bundle"]; s=b["snapshot"]
        validate_snapshot(s,expected_namespace="synthetic",expected_analysis_origin="engine_reconstructed")
        assert s["feed"]["freshness"]=="fresh", s["warnings"]
        assert s["setup_state"]!="NO ANALYSIS"
        assert all(s["timeframes"][tf]["snr"]["value"] is not None for tf in TIMEFRAMES)
        assert all(s["timeframes"][tf]["snr"]["completed"] for tf in TIMEFRAMES)
        assert b["snapshot"]==runtime.engine.history[-1]
        for tf,bars in b["candles"].items():
            for c in bars: validate_candle(c,s["instrument"],s["as_of_utc"])
        evidence.append(dict(id=s["snapshot_id"],as_of=s["as_of_utc"],state=s["setup_state"],
            scenarios=[s["preferred_scenario"],s["alternative_scenario"]],
            pmh=next((x for x in s["levels"] if x["id"]=="session:pmh"),None),
            provisional=s["provisional_candle"] is not None,
            snr={tf:s["timeframes"][tf]["snr"]["value"] for tf in TIMEFRAMES},
            processing_seconds=time.perf_counter()-start))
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
        assert v.get("bundle"),v
        s=v["bundle"]["snapshot"]
        assert s["feed"]["freshness"]=="fresh",s["warnings"]
        assert all(s["timeframes"][tf]["snr"]["value"] is not None for tf in TIMEFRAMES)
        evidence.append(dict(id=s["snapshot_id"],as_of=s["as_of_utc"],state=s["setup_state"],
            scenarios=[s["preferred_scenario"],s["alternative_scenario"]],
            pmh=next((x for x in s["levels"] if x["id"]=="session:pmh"),None),
            provisional=s["provisional_candle"] is not None,
            snr={tf:s["timeframes"][tf]["snr"]["value"] for tf in TIMEFRAMES},
            processing_seconds=time.perf_counter()-start))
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
    assert v.get("bundle"),v
    assert v["bundle"]["snapshot"]["provenance"]["dataset_id"]!=old
    wrong=source.view(); wrong["completed"]=deepcopy(wrong["completed"])
    wrong["completed"][-1]["instrument"]["contract_id"]="SYNTH:MNQ:2027-03"
    runtime.consume(wrong)
    assert runtime.publication.get()["bundle"] is None
    runtime.close(); source.close()
    assert runtime.publication.get()["status"]=="stopped"
    if os.environ.get("INTEGRATION_EVIDENCE"):
        Path(os.environ["INTEGRATION_EVIDENCE"]).write_text(json.dumps(evidence,indent=2))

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
        assert state.get("bundle"),state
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
