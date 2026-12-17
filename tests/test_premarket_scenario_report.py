"""B03 pure scenario report projection: synthetic fixtures only (PR9 §7 IDs noted)."""
import copy
import json
from pathlib import Path

import pytest

from src.live_contracts import identity, validate_snapshot
from src.premarket_scenario_report import (
    INVALIDATION_PENDING, LEVEL_SLOTS, SNR_ORDER, STRUCTURE_ORDER, build_scenario_report,
)

BASE = json.loads((Path(__file__).parent / "fixtures/live_first/ready.json").read_text(encoding="utf-8"))
CUT = BASE["as_of_utc"]  # 2026-12-10T14:28:00+00:00


def snr(tf, value, candle="2026-12-10T14:20:00+00:00", known="2026-12-10T14:25:00+00:00"):
    from src.live_contracts import snr_direction
    return dict(timeframe=tf, value=value, direction=snr_direction(value), slope=None, change=None,
                history=[], candle_utc=candle, available_at_utc=known, completed=True,
                availability="available", calculation_version="signed-close14-wilder-atr14-v1")


def ev(i, kind="structure", desc="obs", t="2026-12-10T14:00:00+00:00", completed=True):
    return dict(id=i, kind=kind, description=desc, observed_at_utc=t, available_at_utc=t, completed=completed)


def snapshot(**over):
    s = copy.deepcopy(BASE)
    s.update(over)
    return s


def b01(s, **over):
    i = s["instrument"]
    result = dict(snapshot_id=s["snapshot_id"], session_id=s["session_id"], sequence=s["sequence"],
                  trading_date=s["session_et"]["trading_date"], analysis_cutoff_utc=s["as_of_utc"],
                  analysis_at_utc=s["analysis_at_utc"], runtime_status_at_completion="ready",
                  contract=dict(symbol="MNQ", contract_id=i["contract_id"], contract_name=i["contract_name"],
                                rollover_id=i["rollover_id"]),
                  contract_identity=list(identity(i)), readiness=dict(state="ready", not_ready=[]))
    env = dict(schema_version="1.1.0", request_id="req-1", status="completed", result=result,
               historical=False, actionable=False)
    env.update(over)
    return env


def level(label, price, status="final", known="2026-12-10T13:00:00+00:00"):
    return dict(id="session:" + label, kind="session_level", label=label, timeframe="session",
                zone=dict(lower=price, upper=price), source="independent.sessions.x", status=status,
                available_at_utc=known)


def sidecar(s, **over):
    out = dict(trading_date="2026-12-10", previous_rth_date="2026-12-09", session_id=s["session_id"],
               instrument=copy.deepcopy(s["instrument"]), as_of_utc=CUT, fresh=True,
               levels=[level("pdh", 20100.0), level("pdl", 19900.0),
                       level("pmh", 20050.0, "developing"), level("pml", 19990.0, "developing")],
               drawings=[],
               readiness=dict(previous_day=dict(status="final", reason=None),
                              london=dict(status="unavailable", reason="missing_completed_minutes"),
                              overnight=dict(status="unavailable", reason="missing_completed_minutes"),
                              premarket=dict(status="developing", reason=None)),
               structural_unavailable={"structural": "no_authorized_selection"},
               support_resistance=None, liquidity=None)
    out.update(over)
    return out


def inputs(s=None, **over):
    s = s or snapshot()
    d = dict(b01=b01(s), snapshot=s, contextual_levels=sidecar(s),
             expected_instrument=copy.deepcopy(s["instrument"]),
             publication=dict(expired=False, provisional=False))
    d.update(over)
    return d


def assert_never_actionable(report):
    assert report["informational"] is True and report["actionable"] is False
    text = json.dumps(report)
    for forbidden in ("entry_zone", "stop_loss", "\"targets\"", "risk_distance", "ENTRY VALID",
                      "READY", "\"state\"", "\"preference\"", "\"direction\": \"long\""):
        assert forbidden not in text, forbidden


def test_fixture_is_canonical():
    validate_snapshot(snapshot())


# B03-19 / header
def test_complete_report_is_informational_and_strips_actionable_fields():
    r = build_scenario_report(inputs())
    assert r["status"] == "completed_as_of"
    assert r["label"].endswith("never actionable")
    assert r["source_ref"]["contract"]["contract_id"] == "SYNTH:MNQ:2026-12"
    assert_never_actionable(r)
    assert r["sections"]["entry_stop_targets"]["status"] == "WITHHELD"


# B03-03
@pytest.mark.parametrize("mutate,reason", [
    (lambda d: d.update(expected_instrument=dict(d["expected_instrument"], contract_id="SYNTH:MNQ:2027-03",
                                                rollover_id="synthetic-2027-03")), "wrong_contract"),
    (lambda d: d["b01"]["result"]["contract"].update(contract_id="SYNTH:MNQ:2027-03"), "wrong_contract"),
    (lambda d: d["b01"]["result"].update(sequence=99), "b01_snapshot_mismatch:sequence"),
    (lambda d: d["b01"]["result"].update(analysis_cutoff_utc="2026-12-10T14:29:00+00:00"),
     "b01_snapshot_mismatch:analysis_cutoff_utc"),
    (lambda d: d["b01"]["result"].update(trading_date="2026-12-11"), "b01_snapshot_mismatch:trading_date"),
    (lambda d: d.update(expected_instrument=None), "wrong_contract"),
])
def test_identity_mismatch_fails_closed(mutate, reason):
    d = inputs()
    mutate(d)
    r = build_scenario_report(d)
    assert r["status"] == "UNAVAILABLE" and r["reason"] == reason and r["sections"] is None
    assert r["actionable"] is False


# B03-01 / B03-04
@pytest.mark.parametrize("over,reason", [
    (dict(publication=dict(expired=True, provisional=False)), "publication_expired"),
    (dict(publication=dict(expired=False, provisional=True)), "publication_provisional"),
    (dict(b01=None), "b01_envelope_missing"),
])
def test_expired_provisional_or_missing_fails_closed(over, reason):
    r = build_scenario_report(inputs(**over))
    assert r["status"] == "UNAVAILABLE" and r["reason"] == reason


@pytest.mark.parametrize("status", ["pending", "failed"])
def test_pending_or_failed_b01_has_no_report(status):
    s = snapshot()
    r = build_scenario_report(inputs(s, b01=b01(s, status=status)))
    assert r["reason"] == "b01_request_not_completed"


def test_actionable_envelope_rejected():
    s = snapshot()
    assert build_scenario_report(inputs(s, b01=b01(s, actionable=True)))["reason"] == "b01_envelope_not_informational"


# B03-20 / no lookahead
def test_future_evidence_or_malformed_snapshot_fails_closed():
    s = snapshot()
    s["observations"].append(ev("future", t="2026-12-10T14:29:00+00:00"))
    r = build_scenario_report(inputs(s))
    assert r["status"] == "UNAVAILABLE" and r["reason"].startswith("snapshot_invalid")
    s2 = snapshot(schema_version="9.9.9")
    assert build_scenario_report(inputs(s2))["reason"].startswith("snapshot_invalid")


def test_future_contextual_level_withholds_levels_only():
    s = snapshot()
    sc = sidecar(s)
    sc["levels"][0]["available_at_utc"] = "2026-12-10T14:30:00+00:00"
    r = build_scenario_report(inputs(s, contextual_levels=sc))
    assert r["status"] == "completed_as_of"
    assert all(v["status"] == "UNAVAILABLE" for v in r["sections"]["session_levels"]["slots"].values())


# B03-06
@pytest.mark.parametrize("value,label", [
    (1.25, "neutral"), (-1.25, "neutral"), (1.2500001, "bullish"), (-1.2500001, "bearish"),
    (0.0, "neutral"), (1.249999, "neutral"), (3.0, "bullish"), (-3.0, "bearish"),
])
def test_snr_threshold_boundaries(value, label):
    s = snapshot()
    s["timeframes"]["5m"]["snr"] = snr("5m", value)
    row = build_scenario_report(inputs(s))["sections"]["signed_snr"]["rows"]["5m"]
    assert row["direction"] == label and row["value"] == value


def test_six_snr_rows_in_order_and_unavailable_not_zero():
    s = snapshot()
    s["timeframes"]["5m"]["snr"] = dict(s["timeframes"]["5m"]["snr"], availability="zero_atr")
    r = build_scenario_report(inputs(s))
    sec = r["sections"]["signed_snr"]
    assert list(sec["rows"]) == list(SNR_ORDER) and len(sec["rows"]) == 6
    row = sec["rows"]["5m"]
    assert row["status"] == "UNAVAILABLE" and row["value"] is None and row["direction"] is None
    assert row["availability"] == "zero_atr"


# B03-07 / B03-05 cross-check
def test_warmup_disagreement_withholds_row():
    s = snapshot()
    s["timeframes"]["5m"]["snr"] = snr("5m", 2.0)
    r = build_scenario_report(inputs(s, warmup_snr={"5m": snr("5m", -2.0)}))
    assert r["sections"]["signed_snr"]["rows"]["5m"]["status"] == "WITHHELD"
    agree = build_scenario_report(inputs(s, warmup_snr={"5m": snr("5m", 2.0)}))
    assert agree["sections"]["signed_snr"]["rows"]["5m"]["direction"] == "bullish"


# B03-08
def test_choch_does_not_set_bias_and_daily_unavailable():
    s = snapshot()
    s["timeframes"]["4h"]["structure"] = ev("s4h", "bos", "bullish structure")
    s["timeframes"]["1h"]["structure"] = ev("s1h", "bos", "bullish structure")
    s["timeframes"]["15m"]["structure"] = ev("s15", "choch", "bearish CHoCH")
    s["timeframes"]["1m"]["snr"] = snr("1m", -2.0, "2026-12-10T14:26:00+00:00", "2026-12-10T14:27:00+00:00")
    r = build_scenario_report(inputs(s))
    ctx = r["sections"]["higher_timeframe_context"]
    assert list(ctx["frames"]) == list(STRUCTURE_ORDER)
    assert ctx["frames"]["15m"]["kind"] == "choch" and ctx["frames"]["4h"]["description"] == "bullish structure"
    assert ctx["session_bias"]["status"] == "WITHHELD" and "CHoCH" in ctx["session_bias"]["reason"]
    assert ctx["frames"]["1d"]["status"] == "UNAVAILABLE" and ctx["frames"]["5m"]["status"] == "UNAVAILABLE"
    assert r["sections"]["signed_snr"]["rows"]["1m"]["direction"] == "bearish"


# B03-09 / B03-10
def test_eight_level_slots_missing_shown_unavailable_not_fabricated():
    r = build_scenario_report(inputs())
    slots = r["sections"]["session_levels"]["slots"]
    assert list(slots) == [k for k, _ in LEVEL_SLOTS] and len(slots) == 8
    assert slots["pdh"]["price"] == 20100.0 and slots["pdh"]["status"] == "final"
    assert slots["pmh"]["status"] == "developing"
    for k in ("london_high", "london_low", "overnight_high", "overnight_low"):
        assert slots[k]["status"] == "UNAVAILABLE" and slots[k]["price"] is None
        assert slots[k]["reason"] == "missing_completed_minutes"
    assert r["sections"]["session_levels"]["previous_rth_date"] == "2026-12-09"


@pytest.mark.parametrize("over", [dict(session_id="other"), dict(as_of_utc="2026-12-10T14:27:00+00:00")])
def test_sidecar_mismatch_all_levels_unavailable(over):
    s = snapshot()
    r = build_scenario_report(inputs(s, contextual_levels=sidecar(s, **over)))
    assert all(v["price"] is None for v in r["sections"]["session_levels"]["slots"].values())


def test_missing_sidecar_all_levels_unavailable():
    r = build_scenario_report(inputs(contextual_levels=None))
    assert all(v["status"] == "UNAVAILABLE" for v in r["sections"]["session_levels"]["slots"].values())


# B03-12 / B03-13
def test_selected_structure_null_vs_empty_and_unranked_observations():
    s = snapshot()
    r = build_scenario_report(inputs(s))
    st = r["sections"]["significant_structure"]
    assert st["selected"]["support_resistance"]["status"] == "UNAVAILABLE"
    assert st["significance"]["status"] == "WITHHELD"
    dol = [o for o in st["unranked_observations"] if o["id"] == "swing_high"]
    assert dol and "not a target" in dol[0]["note"]
    sel = dict(kind="support_resistance", label="sr", timeframe="15m", zone=dict(lower=20000.0, upper=20001.0),
               source="x", status="invalidated", available_at_utc="2026-12-10T14:00:00+00:00", id="sr1")
    r2 = build_scenario_report(inputs(s, contextual_levels=sidecar(s, support_resistance=[sel], liquidity=[])))
    st2 = r2["sections"]["significant_structure"]["selected"]
    assert st2["support_resistance"]["items"][0]["status"] == "invalidated"
    assert st2["liquidity"] == {"status": "selected", "items": []}


# B03-14 / B03-15 / B03-16 / B03-17
def test_scenarios_withheld_policy_pending_with_legacy_observations_only():
    r = build_scenario_report(inputs())
    sc = r["sections"]["scenarios"]
    assert len(sc) == 1 and sc[0]["slot"] == "Conditional observation A"
    assert sc[0]["candidate_id"] == "synthetic:example:long" and sc[0]["status"] == "WITHHELD"
    assert all(st["status"] == "policy_pending" for st in sc[0]["steps"])
    assert sc[0]["steps"][-1]["step"] == "distinct_subsequent_micro_bos"
    assert sc[0]["legacy_observations"][0]["label"] == "legacy transition observed"
    assert sc[0]["invalidation"]["criteria"] == INVALIDATION_PENDING
    assert r["sections"]["ranking"]["status"] == "WITHHELD"
    assert_never_actionable(r)


def test_reversal_family_and_two_slots_stable_order():
    s = snapshot()
    alt = copy.deepcopy(s["preferred_scenario"])
    alt.update(id="synthetic:example:short", preference="alternative", direction="short", family="reversal",
               entry_zone=None, stop_loss=None, targets=[], risk_distance_points=None, state="WATCH")
    s["alternative_scenario"] = alt
    sc = build_scenario_report(inputs(s))["sections"]["scenarios"]
    assert [x["slot"] for x in sc] == ["Conditional observation A", "Conditional observation B"]
    assert sc[1]["family"] == "reversal" and sc[1]["steps"][3]["step"] == "qualifying_mss"


def test_unsupported_family_withheld_and_zero_candidates():
    s = snapshot()
    s["preferred_scenario"]["family"] = "orb"
    sc = build_scenario_report(inputs(s))["sections"]["scenarios"]
    assert "unsupported family" in sc[0]["reason"] and "steps" not in sc[0]
    s2 = snapshot(preferred_scenario=None, setup_state="WAIT", drawings=[])
    assert build_scenario_report(inputs(s2))["sections"]["scenarios"] == []


def test_stale_feed_labelled_and_scenarios_withheld_for_data_quality():
    s = snapshot()
    s["feed"].update(freshness="stale")
    s["preferred_scenario"]["state"] = "WAIT"
    s["setup_state"] = "WAIT"
    s["drawings"] = []
    r = build_scenario_report(inputs(s))
    assert "feed_not_fresh_at_cutoff" in r["warnings"]
    assert "data quality" in r["sections"]["scenarios"][0]["reason"]


# B03-02 / B03-21
def test_pure_detached_and_deterministic():
    d = inputs()
    before = copy.deepcopy(d)
    a = build_scenario_report(d)
    assert d == before
    b = build_scenario_report(copy.deepcopy(before))
    assert a == b
    d["snapshot"]["timeframes"]["4h"]["structure"] = ev("late")
    assert a["sections"]["higher_timeframe_context"]["frames"]["4h"]["status"] == "UNAVAILABLE"


def test_non_mapping_input():
    assert build_scenario_report(None)["status"] == "UNAVAILABLE"


# ---- Review regressions (CHANGES_REQUIRED on 938ddb5) ----

def _sel(i="sr1", known="2026-12-10T14:00:00+00:00", lower=20000.0, upper=20001.0):
    return dict(id=i, kind="support_resistance", label=i, timeframe="15m", zone=dict(lower=lower, upper=upper),
                source="x", status="active", available_at_utc=known)


# B03-12 / B03-20: selected structure known after cutoff is withheld (no lookahead)
def test_selected_structure_after_cutoff_withheld():
    s = snapshot()
    sc = sidecar(s, support_resistance=[_sel(known="2026-12-10T14:29:00+00:00")], liquidity=[])
    st = build_scenario_report(inputs(s, contextual_levels=sc))["sections"]["significant_structure"]["selected"]
    assert st["support_resistance"]["status"] == "UNAVAILABLE"
    assert "after cutoff" in st["support_resistance"]["reason"]


# B03-03 / B03-12: mismatched sidecar cannot supply selected structure
@pytest.mark.parametrize("over", [dict(session_id="other"), dict(as_of_utc="2026-12-10T14:27:00+00:00"),
                                  dict(trading_date="2026-12-11")])
def test_mismatched_sidecar_structure_unavailable(over):
    s = snapshot()
    sc = sidecar(s, support_resistance=[_sel()], liquidity=[], **over)
    r = build_scenario_report(inputs(s, contextual_levels=sc))
    st = r["sections"]["significant_structure"]["selected"]
    assert st["support_resistance"]["status"] == "UNAVAILABLE" and st["liquidity"]["status"] == "UNAVAILABLE"
    assert all(v["price"] is None for v in r["sections"]["session_levels"]["slots"].values())


# B03-10: level validation
@pytest.mark.parametrize("mutate", [
    lambda lv: lv["zone"].update(lower=float("nan"), upper=float("nan")),
    lambda lv: lv["zone"].update(lower=float("inf"), upper=float("inf")),
    lambda lv: lv["zone"].update(lower=None, upper=None),
    lambda lv: lv["zone"].update(lower=20100.1, upper=20100.1),   # off tick
    lambda lv: lv["zone"].update(lower=20101.0, upper=20100.0),   # inverted
    lambda lv: lv.update(status="confirmed_by_magic"),            # not allowlisted
])
def test_invalid_level_unavailable_never_final(mutate):
    s = snapshot()
    sc = sidecar(s)
    mutate(sc["levels"][0])
    slot = build_scenario_report(inputs(s, contextual_levels=sc))["sections"]["session_levels"]["slots"]["pdh"]
    assert slot["status"] == "UNAVAILABLE" and slot["price"] is None


def test_duplicate_level_label_fails_levels_closed():
    s = snapshot()
    sc = sidecar(s)
    sc["levels"].append(level("pdh", 20200.0))
    sec = build_scenario_report(inputs(s, contextual_levels=sc))["sections"]["session_levels"]
    assert sec["status"] == "UNAVAILABLE" and "duplicate" in sec["reason"]
    assert all(v["price"] is None for v in sec["slots"].values())


def test_final_level_before_window_end_unavailable():
    s = snapshot()
    sc = sidecar(s)
    sc["readiness"]["previous_day"].update(start_utc="2026-12-09T14:30:00+00:00",
                                           end_utc="2026-12-10T21:00:00+00:00")
    slot = build_scenario_report(inputs(s, contextual_levels=sc))["sections"]["session_levels"]["slots"]["pdh"]
    assert slot["status"] == "UNAVAILABLE"


# B03-20: malformed inputs fail closed with a reason, never raise
@pytest.mark.parametrize("over,reason", [
    (dict(publication="nope"), "publication_flags_missing_or_malformed"),
    (dict(publication=dict(expired="no", provisional=False)), "publication_flags_missing_or_malformed"),
    (dict(contextual_levels=["x"]), "contextual_levels_malformed"),
    (dict(warmup_snr=["x"]), "warmup_snr_malformed"),
    (dict(contextual_levels="x"), "contextual_levels_malformed"),
])
def test_malformed_inputs_fail_closed(over, reason):
    r = build_scenario_report(inputs(**over))
    assert r["status"] == "UNAVAILABLE" and r["reason"] == reason and r["actionable"] is False


def test_malformed_sidecar_contents_never_raise():
    s = snapshot()
    sc = sidecar(s, levels=[{"label": "pdh"}], readiness="bad")
    r = build_scenario_report(inputs(s, contextual_levels=sc))
    assert r["status"] == "UNAVAILABLE" and r["reason"].startswith("malformed_input")


# B03-03 / B03-20: publication flags must be explicit
def test_missing_publication_fails_closed():
    d = inputs()
    del d["publication"]
    r = build_scenario_report(d)
    assert r["status"] == "UNAVAILABLE" and r["reason"] == "publication_flags_missing_or_malformed"
