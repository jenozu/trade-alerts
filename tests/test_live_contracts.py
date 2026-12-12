"""Contract regressions only; not a strategy or historical research experiment."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
from pathlib import Path

import pytest

from src.live_contracts import (
    ContractError, TIMEFRAMES, validate_snapshot, validate_snapshot_sequence,
    validate_candle, validate_candle_series, validate_record_event, validate_event_sequence,
    snr_direction, risk_amount, topstep_lines, snapshots_visible_at, digest,
)
from tests.fixtures.live_first.generate import (
    CASES, history, session_snapshots, aggregate_complete, integrity_cases, instrument,
    recording_examples, candle, DAY, iso,
)

ROOT=Path(__file__).parent/"fixtures"/"live_first"


@pytest.fixture(scope="module")
def sample():
    rows=history()
    snapshots=session_snapshots("bullish_continuation",rows)
    return rows,snapshots,integrity_cases(rows,snapshots)


@pytest.mark.parametrize("name",["no_analysis.json","ready.json"])
def test_committed_json(name):
    value=json.loads((ROOT/name).read_text(encoding="utf-8"))
    assert validate_snapshot(value)==value
    assert value["provenance"]["analysis_origin"]=="manual_example"


@pytest.mark.parametrize("value,direction",[(1.25,"neutral"),(-1.25,"neutral"),(0,"neutral"),(1.25001,"bullish"),(-1.25001,"bearish")])
def test_signed_direction_boundaries(value,direction):
    assert snr_direction(value)==direction


@pytest.mark.parametrize("case",list(CASES))
def test_behavior_fixture_contract(case):
    rows=history(case)
    snaps=session_snapshots(case,rows)
    assert snaps[-1]["setup_state"]==CASES[case][2]
    assert all(s["instrument"]["data_source"]=="synthetic" for s in snaps)
    assert [s["session_et"]["timestamp"][11:16] for s in snaps]==["07:00","09:00","09:25","09:28","09:29","09:30","09:37"]
    assert all(s["provenance"]["strategy_version"]=="not_executed" for s in snaps)


def test_history_determinism_and_warmup(sample):
    rows,snaps,_=sample
    assert rows==history()
    for tf in TIMEFRAMES:
        series=aggregate_complete(rows,tf)
        assert len(series)>=30
        validate_candle_series(series,instrument(),tf)
    assert len(snaps)==7


@pytest.mark.parametrize("case",["duplicate_candles","out_of_order","instrument_mismatch","rollover_mixed_invalid"])
def test_reject_bad_series(sample,case):
    with pytest.raises(ContractError):
        validate_candle_series(sample[2][case],instrument(),"1m")


def test_gap_and_new_contract(sample):
    bad=sample[2]
    assert len(validate_candle_series(bad["missing_candles"],instrument(),"1m"))==1
    assert validate_candle_series(bad["rollover_new_contract"],instrument("2027-03"),"1m")==[]


@pytest.mark.parametrize("case",["stale_snapshot","disconnected_snapshot","reconnecting_snapshot","reconnected_snapshot","warmup_snapshot","missing_snr_snapshot","provisional_snapshot"])
def test_integrity_snapshots(sample,case):
    validate_snapshot(sample[2][case])


def test_provisional_never_confirms(sample):
    s=deepcopy(sample[2]["provisional_snapshot"])
    s["preferred_scenario"]["state"]=s["setup_state"]="ENTRY VALID"
    s["preferred_scenario"]["confirmations"][-1].update(status="completed",evidence_id="provisional_retest")
    with pytest.raises(ContractError):
        validate_snapshot(s)


@pytest.mark.parametrize("mutation",["future","stale","wrong_tick","wrong_symbol","wrong_snr","missing_key","extra","wrong_stop","five_targets","bad_reference","wrong_et","nonfinite"])
def test_fail_closed(sample,mutation):
    s=deepcopy(sample[1][-1])
    if mutation=="future":
        s["last_completed_candle"]["received_at_utc"]="2026-12-11T14:00:00+00:00"
    elif mutation=="stale":
        s["feed"]["freshness"]="stale"
    elif mutation=="wrong_tick":
        s["preferred_scenario"]["stop_loss"]+=.01
    elif mutation=="wrong_symbol":
        s["instrument"]["symbol"]="NQ"
    elif mutation=="wrong_snr":
        s["timeframes"]["1m"]["snr"]["direction"]="neutral"
    elif mutation=="missing_key":
        del s["sequence"]
    elif mutation=="extra":
        s["probability"]=0.9
    elif mutation=="wrong_stop":
        s["preferred_scenario"]["stop_loss"]=s["preferred_scenario"]["entry_zone"]["upper"]+1
    elif mutation=="five_targets":
        s["preferred_scenario"]["targets"]*=3
    elif mutation=="bad_reference":
        s["preferred_scenario"]["confirmations"][0]["evidence_id"]="absent"
    elif mutation=="wrong_et":
        s["session_et"]["timestamp"]="2026-12-10T10:37:00-05:00"
    else:
        s["timeframes"]["1m"]["snr"]["value"]=float("nan")
    with pytest.raises(ContractError):
        validate_snapshot(s)


def test_snapshot_order_revision_and_recovery(sample):
    snaps=sample[1]
    stream=sample[2]["restart_recovery_stream"]
    validate_snapshot_sequence(stream)
    assert snapshots_visible_at(stream,snaps[-1]["analysis_at_utc"])==snaps
    assert snapshots_visible_at(stream,stream[-1]["analysis_at_utc"])==stream
    with pytest.raises(ContractError):
        validate_snapshot_sequence(sample[2]["invalid_snapshot_order"])
    with pytest.raises(ContractError):
        validate_snapshot_sequence(snaps+[snaps[-1]])
    assert digest(snaps[-1])==digest(validate_snapshot(snaps[-1]))


def test_risk_and_line_scope(sample):
    i=instrument()
    assert float(risk_amount(i,20,4)["gross_usd"])==160
    assert risk_amount(i,20,4)["total_usd"] is None
    assert float(risk_amount(i,20,4,4.5)["total_usd"])==164.5
    s=sample[1][-1]
    with pytest.raises(ContractError):
        topstep_lines(s,i["contract_id"])
    lines=topstep_lines(s,i["contract_id"],allow_synthetic=True)
    assert lines and all(set(x)=={"id","label","price"} for x in lines)
    assert len(lines)<len(s["drawings"])
    with pytest.raises(ContractError):
        topstep_lines(s,"NQ",allow_synthetic=True)
    assert {d["id"] for d in sample[1][0]["drawings"]}=={d["id"] for d in s["drawings"]}


def test_recording_practice_and_actual_separate(sample):
    s=sample[1][-1]
    events=recording_examples(s)
    validate_event_sequence(events,instrument())
    e=deepcopy(events[3])
    e["kind"]="manual_fill"
    e["origin"]="manual_actual"
    with pytest.raises(ContractError):
        validate_record_event(e,instrument())
    i=instrument()
    i.update(contract_id="CON.F.US.MNQ.Z26",data_source="projectx_live",metadata_verified=True)
    e["instrument"]=i
    assert validate_record_event(e,i)["details"]["fees_usd"] is None
    bad=deepcopy(events)
    bad[1]["related_event_id"]=bad[-1]["event_id"]
    with pytest.raises(ContractError):
        validate_event_sequence(bad,instrument())


def test_available_zero_and_unknown_are_distinct():
    s=json.loads((ROOT/"ready.json").read_text())
    assert s["last_completed_candle"]["volume"]==0
    assert s["timeframes"]["1m"]["snr"]["value"]==0
    assert s["timeframes"]["5m"]["snr"]["value"] is None
    s["timeframes"]["5m"]["snr"]["value"]=0
    with pytest.raises(ContractError):
        validate_snapshot(s)


def test_bad_candle_and_incomplete_visibility():
    c=candle(DAY,80000,80004,completed=False)
    validate_candle(c)
    with pytest.raises(ContractError):
        validate_candle(c,as_of=iso(DAY))
    c["high"]=c["low"]-.25
    with pytest.raises(ContractError):
        validate_candle(c)


def test_same_contract_projectx_history_and_live_are_compatible():
    i=instrument()
    i.update(contract_id="CON.F.US.MNQ.Z26",data_source="projectx_live",metadata_verified=True)
    old={**i,"data_source":"projectx_history"}
    a=candle(DAY,80000,80004,inst=old)
    b=candle(DAY+timedelta(minutes=1),80004,80008,inst=i)
    assert validate_candle_series([a,b],i,"1m")==[]
    b["instrument"]["contract_id"]="CON.F.US.MNQ.H27"
    with pytest.raises(ContractError):
        validate_candle_series([a,b],i,"1m")


def test_consumer_mode_guard_and_iterator_replay(sample):
    s=sample[1][-1]
    assert validate_snapshot(s,expected_namespace="synthetic",expected_analysis_origin="manual_example")==s
    with pytest.raises(ContractError):
        validate_snapshot(s,expected_namespace="projectx",expected_analysis_origin="engine_recorded")
    assert snapshots_visible_at(iter(sample[1]),s["analysis_at_utc"])==sample[1]


def test_stale_completed_bar_and_stale_scenario_gate(sample):
    s=deepcopy(sample[2]["stale_snapshot"])
    s["feed"]["freshness"]="fresh"
    with pytest.raises(ContractError):
        validate_snapshot(s)
    s=deepcopy(sample[1][-1])
    s["feed"]["freshness"]="stale"
    s["setup_state"]="WAIT"
    s["preferred_scenario"]["state"]="READY"
    with pytest.raises(ContractError):
        validate_snapshot(s)


def test_generator_export_roundtrip(tmp_path,monkeypatch):
    from tests.fixtures.live_first import generate as fixtures
    monkeypatch.setattr(fixtures,"CASES",{"bullish_continuation":CASES["bullish_continuation"]})
    fixtures.generate(tmp_path)
    manifest=json.loads((tmp_path/"manifest.json").read_text(encoding="utf-8"))
    assert manifest["source"]=="SYNTHETIC ONLY"
    assert manifest["schema_version"]=="1.0.0"
    folder=tmp_path/"bullish_continuation"
    snaps=json.loads((folder/"snapshots.json").read_text(encoding="utf-8"))
    validate_snapshot_sequence(snaps)
    for tf in TIMEFRAMES:
        rows=[json.loads(line) for line in (folder/(tf+".jsonl")).read_text(encoding="utf-8").splitlines()]
        validate_candle_series(rows,instrument(),tf)
        assert len(rows)>=30
    assert len(snaps)==7
    assert manifest["cases"]["bullish_continuation"]["snapshot_count"]==7
    events=json.loads((tmp_path/"recording_events.json").read_text(encoding="utf-8"))
    validate_event_sequence(events,instrument())
    integrity=json.loads((tmp_path/"integrity_cases.json").read_text(encoding="utf-8"))
    validate_snapshot(integrity["provisional_snapshot"])
