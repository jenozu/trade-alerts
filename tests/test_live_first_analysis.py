"""Synthetic engine integration and separately labelled legacy-observation tests."""
from copy import deepcopy
from datetime import timedelta
import json
import os
from pathlib import Path

import pytest

from src import live_first_analysis as engine
from src.live_contracts import ContractError, validate_snapshot, validate_snapshot_sequence, validate_scenario, utc
from tests.fixtures.live_first.generate import DAY, candle, history, instrument, iso
from structure import load_strategy_config
from sessions import load_sessions_config
from tests.test_live_setup_state import _candidate, _observation, _reversal_replay, _continuation_replay


def make_engine(**kwargs):
    return engine.ContinuousAnalysis(instrument(), load_strategy_config(), load_sessions_config(),
        dataset_id="synthetic:engine-integration", max_completed_age_seconds=90,
        analysis_origin="engine_reconstructed", **kwargs)


def test_missing_stale_incomplete_and_contract_mismatch(tmp_path):
    start = DAY + timedelta(hours=9, minutes=25)
    e = make_engine()
    missing = e.update([], as_of_utc=iso(start))
    assert missing["setup_state"] == "NO ANALYSIS"
    bar = candle(start, 80000, 80004)
    provisional = candle(start, 80000, 80004, completed=False)
    p = e.update([], as_of_utc=provisional["received_at_utc"], provisional=provisional)
    assert p["provisional_candle"] == provisional
    assert p["last_completed_candle"] is None
    with pytest.raises(ContractError):
        e.update([provisional], as_of_utc=iso(start + timedelta(minutes=1)))
    with pytest.raises(ContractError):
        e.update([bar], as_of_utc=iso(start + timedelta(seconds=30)))
    wrong = deepcopy(bar)
    wrong["instrument"] = instrument("2027-03")
    with pytest.raises(ContractError):
        e.update([wrong], as_of_utc=iso(start + timedelta(minutes=1)))
    stale = e.update([bar], as_of_utc=iso(start + timedelta(minutes=4)))
    assert stale["feed"]["freshness"] == "stale"
    assert stale["setup_state"] == "NO ANALYSIS"
    assert stale["drawings"] == []
    assert all(v["snr"]["value"] is None for v in stale["timeframes"].values())
    with pytest.raises(ContractError):
        e.update([], as_of_utc=iso(start + timedelta(minutes=5)))
    assert len(e.history) == 3
    validate_snapshot_sequence(e.history)
    stale["warnings"].append("mutation")
    assert "mutation" not in e.history[-1]["warnings"]
    saved = engine.write_snapshot(e.history[-1], tmp_path)
    assert json.loads(saved.read_text()) == e.history[-1]
    assert json.loads((tmp_path / "latest.json").read_text()) == e.history[-1]
    with pytest.raises(FileExistsError):
        engine.write_snapshot(e.history[-1], tmp_path)


def test_gap_and_session_rollover():
    start = DAY + timedelta(hours=16, minutes=50)
    e = make_engine()
    a = candle(start, 80000, 80004)
    b = candle(start + timedelta(minutes=2), 80004, 80008)
    s = e.update([a,b], as_of_utc=b["close_utc"])
    assert s["feed"]["freshness"] == "degraded"
    assert s["setup_state"] == "NO ANALYSIS"
    assert "missing candle interval" in s["feed"]["reason"]
    t = e.update([a,b], as_of_utc=iso(DAY + timedelta(hours=18)))
    assert t["session_id"] != s["session_id"]
    assert t["sequence"] == 1
    assert t["session_et"]["trading_date"] != s["session_et"]["trading_date"]


def test_signed_snr_contract_boundary():
    e = make_engine()
    reading = engine.unavailable_snr("1m")
    with pytest.raises(ContractError):
        e.update([], as_of_utc=iso(DAY), signed_snr={"1m":reading},
                 snr_instrument=instrument("2027-03"))
    with pytest.raises(ContractError):
        e.update([], as_of_utc=iso(DAY), signed_snr={"5m":reading},
                 snr_instrument=instrument())
    s = e.update([], as_of_utc=iso(DAY), signed_snr={"1m":reading},
                 snr_instrument=instrument())
    assert s["timeframes"]["1m"]["snr"] == reading


def manual_wire(legacy):
    return dict(session_id="synthetic:manual-transition-test", as_of_utc=legacy["as_of"],
        warnings=[], observations=[], htf_context="bullish", ltf_momentum=None,
        preferred_scenario=None, alternative_scenario=None,
        levels=[], liquidity=[], fair_value_gaps=[], support_resistance=[], drawings=[])


@pytest.mark.parametrize("family", ["reversal","continuation"])
@pytest.mark.parametrize("direction", ["long","short"])
def test_manual_legacy_transition_mapping(monkeypatch, family, direction):
    # Hand-authored legacy observation flags, NOT candle-derived scenario outcomes.
    e = make_engine()
    candidate = _candidate(direction,family)
    records = {}
    ids = set()
    observations = (_reversal_replay if family=="reversal" else _continuation_replay)(direction)
    expected = (["WATCH","WATCH","WATCH","READY","READY","READY","ENTRY VALID"] if family=="reversal"
                else ["WATCH","WATCH","READY","READY","READY","READY","ENTRY VALID"])
    actual = []
    for n, legacy in enumerate(observations):
        present = deepcopy(candidate)
        if n == len(observations)-1:
            present["scenario_status"] = "ENTRY VALID"
        monkeypatch.setattr(engine,"build_trade_plan",lambda *_:dict(preferred=present,alternate=None))
        wire = manual_wire(legacy)
        at = legacy["as_of"]
        e._adapt_scenarios(wire,legacy,records,stamp=at,event_at=at,new_bar=True)
        scenario = wire["preferred_scenario"]
        validate_scenario(scenario,instrument(),at)
        assert set(scenario["evidence_ids"]) <= {o["id"] for o in wire["observations"]}
        ids.add(scenario["id"])
        actual.append(scenario["state"])
    assert actual == expected
    assert len(ids) == 1
    # A provisional/repeated update does not advance or emit an actionable state.
    wire = manual_wire(observations[-1])
    e._adapt_scenarios(wire,observations[-1],records,stamp=at,event_at=at,new_bar=False)
    assert wire["setup_state"] == "READY"
    # Outside the legacy entry window, an existing invalidation remains visible.
    invalid = _observation(direction, price=70.0 if direction=="long" else 200.0)
    invalid["as_of"] = "2026-09-04T14:31:00+00:00"
    wire = manual_wire(invalid)
    e._adapt_scenarios(wire,invalid,records,stamp=invalid["as_of"],event_at=invalid["as_of"],new_bar=True)
    assert wire["preferred_scenario"]["state"] == "INVALIDATED"


def test_engine_generated_premarket_snapshots():
    # Use actual normalized synthetic candles, not fixture scenario dictionaries.
    start = DAY - timedelta(days=2) + timedelta(hours=18)
    bars = [b for b in history("bullish_continuation") if utc(b["open_utc"],"test") >= start]
    gap = (iso(DAY-timedelta(days=1)+timedelta(hours=17)),
           iso(DAY-timedelta(days=1)+timedelta(hours=18)))
    times = [iso(DAY+timedelta(hours=9,minutes=m)) for m in (25,28,29,30,31)]
    e = make_engine(approved_gaps=[gap])
    snapshots = list(e.replay(bars,times))
    validate_snapshot_sequence(snapshots)
    for snap in snapshots:
        validate_snapshot(snap, expected_analysis_origin="engine_reconstructed")
        assert snap["feed"]["freshness"] == "fresh", snap["warnings"]
        assert snap["setup_state"] != "NO ANALYSIS"
        assert snap["levels"]
        assert all(v["snr"]["value"] is None for v in snap["timeframes"].values())
        assert snap["provenance"]["analysis_origin"] == "engine_reconstructed"
    levels = [next(v for v in s["levels"] if v["id"]=="session:pmh") for s in snapshots]
    assert [v["status"] for v in levels] == ["developing"]*3+["final"]*2
    assert len({next(d["id"] for d in s["drawings"] if d["label"]=="pmh") for s in snapshots}) == 1
    assert snapshots[0]["setup_state"] != "ENTRY VALID"
    assert snapshots[1]["setup_state"] != "ENTRY VALID"
    # Same cutoff with strictly truncated input gives byte-identical output.
    truncated = [b for b in bars if b["received_at_utc"] <= times[0]]
    again = next(make_engine(approved_gaps=[gap]).replay(truncated,times[:1]))
    assert engine.canonical_bytes(again) == engine.canonical_bytes(snapshots[0])
    assert e.history == tuple(snapshots)
    # Only actual engine output is exported; no manual scenario fixtures.
    output = os.environ.get("LIVE_FIRST_EXAMPLE_DIR")
    if output:
        for snap in snapshots:
            engine.write_snapshot(snap, output)
        (Path(output)/"manifest.json").write_text(json.dumps({
            "source":"synthetic candles", "analysis_origin":"engine_reconstructed",
            "snapshots":[{"id":s["snapshot_id"],"as_of":s["as_of_utc"],"state":s["setup_state"],
                          "digest":engine.digest(s)} for s in snapshots]},indent=2))
