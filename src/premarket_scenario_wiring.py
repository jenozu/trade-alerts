"""B03 wiring: B02 producer outputs -> pure scenario report inputs.

Called once, when a manual B01 refresh completes, with the exact publication
value that completed it. Never reads a clock, provider or the publication
store, never renews a lease and never recomputes SNR, levels or structure.

Producer fields the B03 contract needs (``REQUIRED_DISPLAY_FIELDS`` and
``REQUIRED_SIDECAR_FIELDS``). Any missing field fails the report closed with
``producer_fields_missing:<comma separated list>``.

Publication flags are always explicit:

* ``expired``: the value carries no bundle or the lease-gated status
  ``publication_expired`` (``Publication.get`` enforces the lease);
* ``provisional``: the status is not a completed publication status
  (``ready`` or the B02 ``context_ready_analysis_pending``), e.g. ``updating``
  or ``warming_up_or_degraded``.

Level readiness windows are required: a session pair whose readiness lacks
``start_utc`` or ``end_utc`` has its levels removed here, so the pure report
shows that pair UNAVAILABLE instead of skipping the window check.

The published sidecar has no per-category "evaluated" marker: an empty
structural selection looks exactly like one the producer omitted. A structural
category with no entries is therefore UNAVAILABLE, never "none". Reading it as
none needs the producer to publish an explicit marker (for example
``structural_evaluated: ["liquidity", ...]``) for this adapter to require.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

from src.premarket_scenario_report import LEVEL_SLOTS, _fail_closed, build_scenario_report

COMPLETED_STATUSES = frozenset({"ready", "context_ready_analysis_pending"})
REQUIRED_DISPLAY_FIELDS = ("contextual_levels", "warmup_snr")
REQUIRED_SIDECAR_FIELDS = ("snapshot_id", "session_id", "instrument", "as_of_utc", "trading_date",
                           "previous_rth_date", "fresh", "readiness", "entries", "structural_unavailable")
READINESS_WINDOW_MISSING = "readiness_window_missing"
SELECTION_NOT_REPORTED = "selection_evaluation_not_reported"


def publication_flags(value: Mapping[str, Any] | None) -> dict[str, bool]:
    value = value or {}
    status = value.get("status")
    expired = not value.get("bundle") or status == "publication_expired"
    return {"expired": bool(expired), "provisional": status not in COMPLETED_STATUSES}


def missing_producer_fields(value: Mapping[str, Any] | None) -> list[str]:
    display = (value or {}).get("display")
    if not isinstance(display, Mapping):
        return ["display"]
    missing = [f"display.{k}" for k in REQUIRED_DISPLAY_FIELDS if k not in display]
    sidecar = display.get("contextual_levels")
    if isinstance(sidecar, Mapping):
        missing += [f"display.contextual_levels.{k}" for k in REQUIRED_SIDECAR_FIELDS if k not in sidecar]
    elif "contextual_levels" in display:
        missing.append("display.contextual_levels(mapping)")
    return missing


def adapt_sidecar(sidecar: Mapping[str, Any]) -> dict[str, Any]:
    """Published B02 sidecar (``entries``) -> pure-report sidecar (``levels``)."""
    readiness = {}
    for pair, report in dict(sidecar["readiness"]).items():
        report = dict(report) if isinstance(report, Mapping) else {}
        if not report.get("start_utc") or not report.get("end_utc"):
            report = dict(report, status="unavailable", reason=READINESS_WINDOW_MISSING)
        readiness[pair] = report
    blocked = {label for label, pair in LEVEL_SLOTS
               if readiness.get(pair, {}).get("reason") == READINESS_WINDOW_MISSING}
    blocked |= {label for label, pair in LEVEL_SLOTS if pair not in readiness}
    for label, pair in LEVEL_SLOTS:
        if pair not in readiness:
            readiness[pair] = {"status": "unavailable", "reason": READINESS_WINDOW_MISSING}
    levels, structural = [], {"support_resistance": [], "liquidity": []}
    for entry in sidecar["entries"]:
        category, item = entry["category"], entry["level"]
        if category == "levels":
            if item["label"] not in blocked:
                levels.append(deepcopy(item))
        else:
            structural[category].append(deepcopy(item))
    unavailable = dict(sidecar["structural_unavailable"] or {})
    for key in structural:
        if key in unavailable or "structural" in unavailable:
            structural[key] = None  # producer did not evaluate this selection
        elif not structural[key]:
            # No entries and no listing: not proof the producer evaluated it.
            structural[key], unavailable[key] = None, SELECTION_NOT_REPORTED
    return {
        "session_id": sidecar["session_id"], "instrument": deepcopy(sidecar["instrument"]),
        "as_of_utc": sidecar["as_of_utc"], "trading_date": sidecar["trading_date"],
        "previous_rth_date": sidecar["previous_rth_date"], "fresh": sidecar["fresh"],
        "levels": levels, "readiness": readiness, "structural_unavailable": unavailable, **structural,
    }


def report_from_publication(b01_view: Mapping[str, Any], value: Mapping[str, Any] | None,
                            expected_instrument: Mapping[str, Any] | None) -> dict[str, Any]:
    """Build the report from the exact publication that completed ``b01_view``. Never raises."""
    request_id = b01_view.get("request_id") if isinstance(b01_view, Mapping) else None
    try:
        missing = missing_producer_fields(value)
        if missing:
            return _fail_closed("producer_fields_missing:" + ",".join(missing), request_id)
        snapshot = value["bundle"]["snapshot"] if value.get("bundle") else None
        display = value["display"]
        sidecar = display["contextual_levels"]
        if snapshot is not None and sidecar["snapshot_id"] != snapshot.get("snapshot_id"):
            return _fail_closed("contextual_sidecar_snapshot_mismatch", request_id)
        return build_scenario_report({
            "b01": b01_view,
            "snapshot": snapshot,
            "contextual_levels": adapt_sidecar(sidecar),
            "expected_instrument": expected_instrument,
            "publication": publication_flags(value),
            "warmup_snr": display["warmup_snr"],
        })
    except Exception as exc:  # boundary: wiring never breaks refresh completion
        return _fail_closed(f"wiring_malformed_input: {type(exc).__name__}", request_id)
