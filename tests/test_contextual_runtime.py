"""Runtime publication regression: real engine, synthetic or mocked observations."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
from statistics import median
from time import perf_counter
from zoneinfo import ZoneInfo

import pytest

from src.live_first_runtime import Orchestrator, Publication
from src.live_first_sources import Synthetic
from src.live_contracts import validate_snapshot, stable_drawing_id
from src.contextual_runtime import observation_feed, selected_structural_ids

ET=ZoneInfo("America/New_York")
UTC=ZoneInfo("UTC")


def et(value):
    return datetime.fromisoformat(value).replace(tzinfo=ET).astimezone(UTC)


def short_source(start="2026-12-09T09:30", now="2026-12-10T09:27:30"):
    """Under 24h of exact-contract observations; actual 4h SNR must warm up."""
    source=Synthetic()
    source.rows=[r for r in source.rows if datetime.fromisoformat(r["t"])>=et(start)]
    source.now=et(now)
    return source


def state(runtime):
    value=runtime.publication.get()
    assert value.get("bundle"),(value,runtime.last_error)
    s=value["bundle"]["snapshot"]
    c=value["display"]["contextual_levels"]
    assert validate_snapshot(s)==s
    assert c["snapshot_id"]==s["snapshot_id"]
    assert c["session_id"]==s["session_id"]
    assert c["as_of_utc"]==s["as_of_utc"]
    assert c["instrument"]==s["instrument"]
    assert c["market_feed"]==value["display"]["provider_feed"]
    assert not {"contextual_levels","contextual_processing_ms"} & value["bundle"].keys()
    assert not {"contextual_levels","contextual_processing_ms"} & s.keys()
    ids=[e["drawing"]["id"] for e in c["entries"]]
    assert len(ids)==len(set(ids))
    for e in c["entries"]:
        assert e["drawing"]["id"]==stable_drawing_id(s["instrument"],s["session_id"],e["level"]["id"],e["drawing"]["type"])
        assert e["drawing"]["scenario_id"] is None
    return value,s,c


def labels(c):
    return {e["level"]["label"]:e for e in c["entries"] if e["category"]=="levels"}


def test_actual_warmup_and_finalization_recording_atomicity(capsys):
    class Recorder:
        def __init__(self): self.bundles=[]
        def publish(self,b): self.bundles.append(b)
        def close(self): pass
    source=short_source()
    recorder=Recorder()
    runtime=Orchestrator(approved_gaps=source.gaps,recorder=recorder,
                         publication=Publication(lease_seconds=600))
    metrics=[]
    prior=None
    try:
        for _ in range(5):
            source.step()
            start=perf_counter()
            runtime.consume(source.view())
            total=(perf_counter()-start)*1000
            v,s,c=state(runtime)
            assert c["fresh"] and c["market_feed"]["freshness"]=="fresh"
            assert s["feed"]["freshness"]!="fresh"
            assert v["display"]["analysis_gate"]["state"]=="warming_up"
            assert "4h" in v["display"]["analysis_gate"]["not_ready"]
            assert v["display"]["warmup_snr"]["4h"]["availability"]=="warmup"
            assert s["setup_state"]=="NO ANALYSIS"
            assert s["preferred_scenario"] is None and s["alternative_scenario"] is None
            assert recorder.bundles[-1]==v["bundle"]
            assert s==runtime.engine.history[-1]
            assert len(labels(c))==8
            assert len(v["bundle"]["candles"]["1m"])<=241
            assert len(source.completed)>1000
            if prior:
                assert {x:y["drawing"]["id"] for x,y in labels(prior).items()}=={x:y["drawing"]["id"] for x,y in labels(c).items()}
                for k in ("pdh","pdl","london_high","london_low"):
                    assert labels(prior)[k]==labels(c)[k]
            if c["as_of_utc"]<et("2026-12-10T09:30").isoformat():
                assert c["readiness"]["premarket"]["status"]=="developing"
                assert c["readiness"]["overnight"]["status"]=="developing"
            else:
                assert all(x["status"]=="final" for x in c["readiness"].values())
            prior=c
            metrics.append((len(source.completed),v["display"]["contextual_processing_ms"],total))
        # Measurements from the actual runtime, not a separately timed mock.
        print("CONTEXT_RUNTIME_METRICS",json.dumps(dict(samples=metrics,
            contextual_median_ms=median(x[1] for x in metrics),
            contextual_max_ms=max(x[1] for x in metrics),
            total_median_ms=median(x[2] for x in metrics),
            total_max_ms=max(x[2] for x in metrics))))
    finally: runtime.close()


def test_missing_leading_window_fresh_and_internal_gap_stale_only():
    source=short_source(start="2026-12-10T04:00")
    runtime=Orchestrator(approved_gaps=source.gaps)
    source.step(); runtime.consume(source.view())
    _,s,c=state(runtime)
    assert c["fresh"] and s["setup_state"]=="NO ANALYSIS"
    assert set(labels(c))=={"pmh","pml"}
    assert c["readiness"]["london"]["reason"]=="missing_completed_minutes"
    assert c["readiness"]["overnight"]["reason"]=="missing_completed_minutes"
    assert c["readiness"]["previous_day"]["reason"]=="missing_completed_minutes"
    runtime.close()
    source=short_source()
    source.step()
    v=source.view()
    v["completed"]=[b for b in v["completed"] if b["open_utc"]!=et("2026-12-10T03:00").isoformat()]
    # Synthetic full health with explicitly simulated provider history degradation.
    f=observation_feed(v,dict(as_of_utc=v["as_of_utc"],instrument=v["instrument"],
                            last_completed_candle=v["completed"][-1]),mode="synthetic")
    v["feed"]=dict(f,freshness="degraded",reason="completed_history_integrity",
                   warnings=["unclassified_candle_gaps"])
    runtime=Orchestrator(approved_gaps=source.gaps)
    runtime.consume(v)
    out,s,c=state(runtime)
    assert s["setup_state"]=="NO ANALYSIS"
    assert out["display"]["analysis_gate"]["state"]=="feed_unhealthy"
    assert not c["fresh"] and c["market_feed"]["freshness"]=="degraded"
    assert set(labels(c))=={"pdh","pdl","pmh","pml"}
    assert all(e["drawing"]["status"]=="stale" for e in c["entries"])
    assert c["readiness"]["london"]["missing_minutes"]==1
    assert c["readiness"]["overnight"]["missing_minutes"]==1
    runtime.close()


def test_updating_expiry_disconnect_and_invalid_context(monkeypatch):
    source=short_source()
    p=Publication(lease_seconds=600)
    runtime=Orchestrator(approved_gaps=source.gaps,publication=p)
    source.step(); runtime.consume(source.view())
    original,_,_=state(runtime)
    at=p.at
    p.updating("synthetic")
    assert p.get()["status"]=="updating"
    assert p.at==at
    assert p.get()["display"]==original["display"]
    p.lease=0
    expired=p.get()
    assert expired["bundle"] is None and "display" not in expired
    p.lease=600
    source.step()
    broken=source.view(); broken["feed"]=dict(broken["feed"],freshness="stale",connection="disconnected")
    runtime.consume(broken)
    assert runtime.publication.get()["bundle"] is None
    assert "display" not in runtime.publication.get()
    source.step()
    def bad(*a,**kw): raise ValueError("synthetic contextual failure")
    monkeypatch.setattr("src.live_first_runtime.contextual_display",bad)
    runtime.consume(source.view())
    assert runtime.publication.get()["bundle"] is None
    assert "display" not in runtime.publication.get()
    runtime.consume(None)
    assert runtime.publication.get()["status"]=="awaiting_instrument"
    runtime.close()


def test_unchanged_prefix_does_not_renew_publication_lease():
    source=short_source()
    runtime=Orchestrator(approved_gaps=source.gaps,publication=Publication(lease_seconds=600))
    source.step()
    view=source.view()
    view["provisional"]=None
    runtime.consume(view)
    original,_,_=state(runtime)
    lease_at=runtime.publication.at
    later=deepcopy(view)
    later["as_of_utc"]=(datetime.fromisoformat(view["as_of_utc"])+timedelta(seconds=1)).isoformat()
    runtime.consume(later)
    assert runtime.publication.at==lease_at
    assert runtime.publication.get()==original
    runtime.close()


def test_rollover_and_session_transition_no_old_ids():
    source=short_source(start="2026-12-09T09:30")
    runtime=Orchestrator(approved_gaps=source.gaps,publication=Publication(lease_seconds=600))
    source.step(); runtime.consume(source.view())
    _,_,first=state(runtime)
    # Synthetic exact new contract, same observation times, no prior identity carry.
    v=deepcopy(source.view())
    v["generation"]=2
    new=dict(v["instrument"],contract_id="SYNTH:MNQ:2027-03",contract_name="MNQH27",rollover_id="synthetic-2027-03")
    v["instrument"]=new
    for b in v["completed"]+([v["provisional"]] if v["provisional"] else []): b["instrument"]=new
    runtime.consume(v)
    _,_,second=state(runtime)
    assert second["instrument"]==new
    assert not ({x["drawing"]["id"] for x in first["entries"]}&{x["drawing"]["id"] for x in second["entries"]})
    wrong=deepcopy(v); wrong["completed"][-1]["instrument"]=source.view()["instrument"]
    runtime.consume(wrong)
    assert runtime.publication.get()["bundle"] is None
    runtime.close()
    # Distinct trading dates via actual runtime on a short prefix across the
    # 18:00 boundary; no need to replay thousands of intermediate snapshots.
    source=short_source(start="2026-12-09T09:30",now="2026-12-09T16:58:30")
    runtime=Orchestrator(approved_gaps=source.gaps)
    source.step(); runtime.consume(source.view())
    _,_,before=state(runtime)
    source.now=et("2026-12-09T18:00:30"); source.step()
    runtime.consume(source.view())
    _,_,after=state(runtime)
    assert before["trading_date"]!=after["trading_date"]
    assert before["session_id"]!=after["session_id"]
    assert set(labels(after))=={"pdh","pdl","overnight_high","overnight_low"}
    assert not ({x["drawing"]["id"] for x in before["entries"]}&{x["drawing"]["id"] for x in after["entries"]})
    runtime.close()


def test_provider_health_rebased_without_promoting_or_inventing_receipts():
    source=short_source(); source.step()
    v=source.view()
    s=dict(as_of_utc=v["as_of_utc"],instrument=v["instrument"],last_completed_candle=v["completed"][-1])
    f=observation_feed(v,s,mode="synthetic")
    v["feed"]=f
    cutoff=datetime.fromisoformat(s["as_of_utc"])
    v["provider_expires_utc"]=(cutoff+timedelta(seconds=5)).isoformat()
    s["as_of_utc"]=(cutoff+timedelta(seconds=1,microseconds=333)).isoformat()
    rebased=observation_feed(v,s,mode="live")
    assert rebased["freshness"]=="fresh" and rebased["last_received_utc"]==f["last_received_utc"]
    assert rebased["age_seconds"]==f["age_seconds"]+1.000333
    s["as_of_utc"]=v["provider_expires_utc"]
    assert observation_feed(v,s,mode="live")["freshness"]=="stale"
    v["feed"]=dict(f,freshness="degraded")
    assert observation_feed(v,s,mode="live")["freshness"]=="degraded"
    v["feed"]=dict(f,completed_age_seconds=999)
    with pytest.raises(ValueError): observation_feed(v,s,mode="live")


def test_mock_projectx_warmup_and_live_api_expiry(monkeypatch):
    """Exact provider-shaped identity and feed, entirely offline."""
    from fastapi.testclient import TestClient
    from src import live_first_app
    source=short_source()
    source.step()
    v=source.view()
    v["feed"]=observation_feed(v,dict(as_of_utc=v["as_of_utc"],instrument=v["instrument"],
                                   last_completed_candle=v["completed"][-1]),mode="synthetic")
    inst=dict(v["instrument"],contract_id="CON.F.US.MNQ.Z26",rollover_id="mock-Z26",
              data_source="projectx_history",metadata_verified=True)
    v["instrument"]=inst
    for b in v["completed"]+([v["provisional"]] if v["provisional"] else []):
        b["instrument"]=deepcopy(inst)
    runtime=Orchestrator("mock",approved_gaps=source.gaps)
    runtime.consume(v)
    env,s,c=state(runtime)
    assert c["fresh"] and c["instrument"]==inst and len(labels(c))==8
    assert s["setup_state"]=="NO ANALYSIS"
    assert env["display"]["warmup_snr"]["4h"]["availability"]=="warmup"
    # No lifespan means no worker/provider connection. Exercise the real API
    # expiry guard using only the already generated offline envelope.
    p=Publication(lease_seconds=600)
    p.set(dict(env,mode="live",provider_expires_utc=v["as_of_utc"]))
    monkeypatch.setattr(live_first_app,"Publication",lambda:p)
    client=TestClient(live_first_app.create_app("live",subscription="sim"))
    expired=client.get("/api/state")
    assert expired.status_code==200
    assert expired.json()["status"]=="completed_bar_expired"
    assert expired.json()["bundle"] is None and "display" not in expired.json()
    assert expired.headers["cache-control"]=="no-store"
    runtime.close()


def test_existing_structural_selection_reuses_canonical_drawings_only():
    from src.live_first_sources import inst
    from src.live_contracts import stable_drawing_id
    instrument=inst()
    base=dict(instrument=instrument,session_id="test",feed={"freshness":"fresh"})
    def item(key,label,kind,source):
        return dict(id=key,label=label,kind=kind,source=source,zone={"lower":20000,"upper":20000})
    a=item("pool:old","pdh","liquidity","legacy.liquidity_registry")
    b=item("pool:swing","external_swing_high","liquidity","legacy.liquidity_registry")
    c=item("sr:zone","support","support_resistance","legacy.confluence_zones")
    d=item("pool:inactive","external_swing_low","liquidity","legacy.liquidity_registry")
    def draw(l,status="active",scenario=None):
        return dict(id=stable_drawing_id(instrument,"test",l["id"],"horizontal_line"),
                    status=status,scenario_id=scenario)
    s=dict(base,liquidity=[a,b,d],support_resistance=[c],drawings=[draw(a),draw(b),draw(c),draw(d,"reached")])
    assert selected_structural_ids(s)=={"liquidity":[b["id"]],"support_resistance":[c["id"]]}
    assert selected_structural_ids(dict(s,feed={"freshness":"stale"})) is None
