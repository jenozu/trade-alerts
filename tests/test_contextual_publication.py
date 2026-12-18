from copy import deepcopy

import pytest

from dashboard.context_fixtures import build_context_fixture
from src.contextual_publication import publish_contextual_levels
from src.live_contracts import ContractError, validate_snapshot, validate_drawing


def test_warmup_publication_does_not_change_canonical_snapshot():
    bundle,bars,config=build_context_fixture()
    s=bundle["snapshot"]
    original=deepcopy(s)
    c=publish_contextual_levels(s,bars,market_feed=bundle["provider_feed"],sessions_config=config)
    assert s==original==validate_snapshot(s)
    assert s["setup_state"]=="NO ANALYSIS" and s["preferred_scenario"] is None
    assert s["timeframes"]["4h"]["snr"]["availability"]=="warmup"
    assert s["feed"]["freshness"]=="stale" and c["fresh"]
    assert c["market_feed"]["freshness"]=="fresh"
    assert len(c["entries"])==8
    assert {r["status"] for r in c["readiness"].values()}=={"final","developing"}
    for e in c["entries"]:
        assert validate_drawing(e["drawing"],s["instrument"],s["as_of_utc"])==e["drawing"]
        assert e["drawing"]["scenario_id"] is None


def test_stable_ids_final_and_independent_missing_windows():
    a,_,_=build_context_fixture()
    b,_,_=build_context_fixture("final")
    c,_,_=build_context_fixture("missing")
    ids=lambda x:{e["drawing"]["id"] for e in x["contextual_levels"]["entries"]}
    assert ids(a)==ids(b) and len(ids(a))==8
    assert ids(c)<ids(a) and len(ids(c))==4
    assert c["contextual_levels"]["readiness"]["london"]["status"]=="unavailable"
    assert c["contextual_levels"]["readiness"]["premarket"]["status"]=="developing"


def test_stale_context_has_no_active_drawings():
    b,_,_=build_context_fixture("stale")
    c=b["contextual_levels"]
    assert not c["fresh"] and c["market_feed"]["freshness"]=="stale"
    assert c["entries"] and all(e["drawing"]["status"]=="stale" for e in c["entries"])


def test_reject_mismatched_cutoff_feed_and_prefix():
    b,bars,config=build_context_fixture()
    s=b["snapshot"]
    f=b["provider_feed"]
    with pytest.raises(ContractError):
        publish_contextual_levels(s,bars[:-1],market_feed=f,sessions_config=config)
    with pytest.raises(ContractError):
        publish_contextual_levels(s,bars,market_feed=dict(f,completed_age_seconds=1),sessions_config=config)
    with pytest.raises(ContractError):
        publish_contextual_levels(s,bars,market_feed=dict(f,age_seconds=1),sessions_config=config)
    bad=deepcopy(bars)
    bad[0]["instrument"]["rollover_id"]="different"
    with pytest.raises(ContractError):
        publish_contextual_levels(s,bad,market_feed=f,sessions_config=config)
