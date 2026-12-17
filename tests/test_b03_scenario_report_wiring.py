"""B03 wiring: a completed manual B01 refresh yields a scenario report built from
the exact completing B02 publication (synthetic source only)."""
import copy
import time

import pytest

from src.live_first_runtime import CONTEXT_FIRST_STATUS, Orchestrator, Publication
from src.live_first_sources import Synthetic
from src.premarket_refresh_service import PremarketRefresh
from src.premarket_scenario_report import UNAVAILABLE
from src.premarket_scenario_wiring import (READINESS_WINDOW_MISSING, adapt_sidecar,
                                           publication_flags, report_from_publication)


def wait_idle(o, timeout=600):
    end = time.monotonic() + timeout
    while o.strategy_busy():
        assert time.monotonic() < end
        time.sleep(0.05)


@pytest.fixture(scope="module")
def completed():
    """Run the real B02 runtime with the B01 refresh hooks exactly as the app does."""
    src = Synthetic(); src.step()
    pub = Publication(lease_seconds=3600)
    refresh = PremarketRefresh(expected_origin="engine_reconstructed")
    o = Orchestrator("synthetic", approved_gaps=src.gaps, publication=pub, background_strategy=True,
                     partial_requested=refresh.has_pending, on_publish=refresh.tick)
    record, created = refresh.request(pub.get(), trigger="manual")
    assert created
    o.consume(src.view())
    value = pub.get()
    refresh.tick(value)
    done = refresh.get(record["request_id"], value)
    wait_idle(o); o.close_worker()
    return refresh, value, done


def test_completed_refresh_yields_an_informational_as_of_report(completed):
    refresh, value, done = completed
    assert value["status"] == CONTEXT_FIRST_STATUS and done["status"] == "completed"
    rep = done["scenario_report"]
    assert rep["status"] == "completed_as_of", rep.get("reason")
    assert rep["informational"] is True and rep["actionable"] is False
    assert rep["historical"] is False and "current" not in rep
    snap = value["bundle"]["snapshot"]
    assert rep["source_ref"]["snapshot_id"] == snap["snapshot_id"] == done["result"]["snapshot_id"]
    assert rep["source_ref"]["analysis_cutoff_utc"] == snap["as_of_utc"]
    slots = rep["sections"]["session_levels"]["slots"]
    assert set(slots) == {"pdh", "pdl", "london_high", "london_low", "overnight_high",
                          "overnight_low", "pmh", "pml"}
    # Every displayed level is backed by a readiness window with both bounds.
    for slot in slots.values():
        if slot["status"] != UNAVAILABLE:
            assert slot["readiness"]["start_utc"] and slot["readiness"]["end_utc"]
    assert rep["sections"]["signed_snr"]["rows"]["5m"]["status"] in ("available", UNAVAILABLE)
    assert rep["sections"]["entry_stop_targets"]["status"] == "WITHHELD"
    # Exposed read-only through the summary exactly like the B01 record.
    summary = refresh.summary(value)
    assert summary["latest"]["scenario_report"] == rep and summary["scheduled"] is False


def test_report_is_frozen_and_the_view_is_detached(completed):
    refresh, value, done = completed
    view = refresh.get(done["request_id"], value)
    view["scenario_report"]["status"] = "tampered"
    assert refresh.get(done["request_id"], None)["scenario_report"] == done["scenario_report"]


def b01(done):
    return {k: v for k, v in done.items() if k != "scenario_report"}


def inst(value):
    return value["bundle"]["snapshot"]["instrument"]


def test_publication_flags_are_explicit():
    assert publication_flags({"status": "ready", "bundle": {}}) == {"expired": True, "provisional": False}
    assert publication_flags({"status": "publication_expired", "bundle": None}) == \
        {"expired": True, "provisional": True}
    assert publication_flags({"status": "updating", "bundle": {"x": 1}}) == \
        {"expired": False, "provisional": True}
    assert publication_flags({"status": CONTEXT_FIRST_STATUS, "bundle": {"x": 1}}) == \
        {"expired": False, "provisional": False}


@pytest.mark.parametrize("status,bundle,reason", [
    ("publication_expired", "keep", "publication_expired"),
    ("updating", "keep", "publication_provisional"),
    ("warming_up_or_degraded", "keep", "publication_provisional"),
])
def test_expired_or_provisional_publication_is_unavailable(completed, status, bundle, reason):
    _, value, done = completed
    v = dict(copy.deepcopy(value), status=status)
    rep = report_from_publication(b01(done), v, inst(value))
    assert rep["status"] == UNAVAILABLE and rep["reason"] == reason and rep["actionable"] is False


def test_mismatched_inputs_are_unavailable(completed):
    _, value, done = completed
    v = copy.deepcopy(value); v["display"]["contextual_levels"]["snapshot_id"] = "other"
    assert report_from_publication(b01(done), v, inst(value))["reason"] == "contextual_sidecar_snapshot_mismatch"
    other = dict(inst(value), contract_id="CON.F.US.MNQ.H27", rollover_id="CON.F.US.MNQ.H27")
    assert report_from_publication(b01(done), value, other)["reason"] == "wrong_contract"
    wrong = copy.deepcopy(b01(done)); wrong["result"]["sequence"] += 1
    assert report_from_publication(wrong, value, inst(value))["reason"] == "b01_snapshot_mismatch:sequence"
    v = copy.deepcopy(value); v["display"]["contextual_levels"]["session_id"] = "synthetic:other"
    rep = report_from_publication(b01(done), v, inst(value))
    assert rep["sections"]["session_levels"]["status"] == UNAVAILABLE


@pytest.mark.parametrize("drop,missing", [
    (("display", "contextual_levels"), "display.contextual_levels"),
    (("display", "warmup_snr"), "display.warmup_snr"),
    (("display", "contextual_levels", "readiness"), "display.contextual_levels.readiness"),
    (("display", "contextual_levels", "entries"), "display.contextual_levels.entries"),
])
def test_missing_producer_fields_fail_closed_and_are_listed(completed, drop, missing):
    _, value, done = completed
    v = copy.deepcopy(value); node = v
    for k in drop[:-1]: node = node[k]
    del node[drop[-1]]
    rep = report_from_publication(b01(done), v, inst(value))
    assert rep["status"] == UNAVAILABLE and rep["reason"] == "producer_fields_missing:" + missing


def test_readiness_without_window_bounds_marks_levels_unavailable(completed):
    _, value, done = completed
    v = copy.deepcopy(value)
    side = v["display"]["contextual_levels"]
    for report in side["readiness"].values():
        report.pop("start_utc", None)
    adapted = adapt_sidecar(side)
    assert adapted["levels"] == []
    assert all(r["reason"] == READINESS_WINDOW_MISSING for r in adapted["readiness"].values())
    rep = report_from_publication(b01(done), v, inst(value))
    assert rep["status"] == "completed_as_of"
    assert all(s["status"] == UNAVAILABLE for s in rep["sections"]["session_levels"]["slots"].values())


def test_synthetic_window_bounds_still_drop_a_published_level():
    # A published final level whose pair lacks end_utc is removed, not shown.
    side = {"snapshot_id": "s", "session_id": "x", "instrument": {}, "as_of_utc": "t", "trading_date": "d",
            "previous_rth_date": "p", "fresh": True, "structural_unavailable": {"structural": "none"},
            "readiness": {"previous_day": {"status": "final", "start_utc": "a"}},
            "entries": [{"category": "levels", "level": {"label": "pdh"}},
                        {"category": "levels", "level": {"label": "pdl"}}]}
    out = adapt_sidecar(side)
    assert out["levels"] == [] and out["support_resistance"] is None and out["liquidity"] is None
    assert out["readiness"]["london"]["reason"] == READINESS_WINDOW_MISSING


def test_old_report_is_never_shown_as_current(completed):
    _, value, _ = completed
    # Replay the same exact publication through a second service: the first
    # report becomes historical after a newer one completes and is never latest.
    snap = value["bundle"]["snapshot"]
    svc = PremarketRefresh(expected_origin="engine_reconstructed")
    early = copy.deepcopy(value)
    early["bundle"]["snapshot"]["analysis_at_utc"] = "2999-01-01T00:00:00+00:00"
    first, _ = svc.request(None)
    svc.tick(early)
    second, _ = svc.request(early)
    later = copy.deepcopy(early)
    s2 = later["bundle"]["snapshot"]
    s2.update(snapshot_id=snap["snapshot_id"] + ":next", sequence=snap["sequence"] + 1)
    later["display"]["contextual_levels"]["snapshot_id"] = s2["snapshot_id"]
    svc.tick(later)
    old = svc.get(first["request_id"], later)
    new = svc.get(second["request_id"], later)
    assert old["status"] == new["status"] == "completed"
    assert old["historical"] is True and old["scenario_report"]["historical"] is True
    assert new["scenario_report"]["historical"] is False
    latest = svc.summary(later)["latest"]
    assert latest["request_id"] == second["request_id"]
    # The old report keeps its own as-of source; it is never re-pointed at newer data.
    assert old["scenario_report"]["source_ref"]["snapshot_id"] == snap["snapshot_id"]
    # Expired publication afterwards: nothing is rebuilt or revived.
    svc.tick({"mode": "synthetic", "status": "publication_expired", "bundle": None})
    assert svc.get(first["request_id"], None)["scenario_report"] == old["scenario_report"]


# The published sidecar is a flat ``entries`` list with no per-category
# "evaluated" marker, so a category with no entries cannot be told apart from
# one the producer never evaluated. It must never read as "none".
def _structural_entry(category):
    return {"category": category, "level": dict(
        id="synthetic:" + category, kind=category, label="Synthetic selected zone", timeframe="15m",
        zone=dict(lower=20000.0, upper=20001.0), source="synthetic-test", status="active",
        available_at_utc="2026-12-10T13:00:00+00:00")}


@pytest.mark.parametrize("unavailable", [{}, None])
@pytest.mark.parametrize("present", [(), ("support_resistance",), ("liquidity",)])
def test_structural_category_without_entries_or_listing_is_unavailable(completed, present, unavailable):
    _, value, done = completed
    v = copy.deepcopy(value)
    side = v["display"]["contextual_levels"]
    cutoff = v["bundle"]["snapshot"]["as_of_utc"]
    side["entries"] = [e for e in side["entries"] if e["category"] == "levels"]
    for category in present:
        entry = _structural_entry(category)
        entry["level"]["available_at_utc"] = cutoff
        side["entries"].append(entry)
    side["structural_unavailable"] = unavailable
    rep = report_from_publication(b01(done), v, inst(value))
    assert rep["status"] == "completed_as_of", rep.get("reason")
    selected = rep["sections"]["significant_structure"]["selected"]
    for category in ("support_resistance", "liquidity"):
        row = selected[category]
        if category in present:
            assert row["status"] == "selected" and [i["id"] for i in row["items"]] == ["synthetic:" + category]
        else:
            assert row == {"status": UNAVAILABLE, "reason": "selection_evaluation_not_reported"}
