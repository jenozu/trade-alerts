"""B03 pure premarket scenario report projection (synthetic, unwired).

Pure transformation of already computed, already published inputs into an
informational as-of report. Specification: Trade Brain PR9 "B03 Premarket
Scenario Report Specification" (sections 4 and 5). No I/O, clock, provider,
recomputation of SNR, session levels or structure, ranking, or strategy rules.

Every report is ``informational=True`` and ``actionable=False``. Entry zones,
stops, targets, risk, setup state and legacy rank are never copied. Cases the
spec ties to unresolved C01 owner decisions are emitted as WITHHELD/UNAVAILABLE
with a reason rather than evaluated.

Input contract (to be satisfied later by B01/B02 wiring)::

    {
      "b01": B01 request view (status, request_id, actionable=False, result{...}),
      "snapshot": canonical live snapshot (validated with validate_snapshot),
      "contextual_levels": calculate_chart_levels() sidecar output or None,
      "expected_instrument": canonical instrument the consumer expects,
      "publication": {"expired": bool, "provisional": bool},   # REQUIRED, explicit
      "warmup_snr": {tf: completed reading} or None,           # optional cross-check
    }
"""
from __future__ import annotations

import math
from copy import deepcopy
from typing import Any, Mapping

from src.live_contracts import (
    ContractError, TIMEFRAMES, identity, same_metadata, snr_direction, utc, zone,
    validate_snapshot, validate_snr,
)

REPORT_VERSION = "b03-scenario-report-0.1.0"
HEADER_LABEL = "Premarket scenario report — informational as-of, never actionable"
SNR_ORDER = ("1m", "5m", "15m", "30m", "1h", "4h")
STRUCTURE_ORDER = ("1d", "4h", "1h", "30m", "15m", "5m", "1m")
LEVEL_SLOTS = (
    ("pdh", "previous_day"), ("pdl", "previous_day"),
    ("london_high", "london"), ("london_low", "london"),
    ("overnight_high", "overnight"), ("overnight_low", "overnight"),
    ("pmh", "premarket"), ("pml", "premarket"),
)
WITHHELD, UNAVAILABLE = "WITHHELD", "UNAVAILABLE"
POLICY_PENDING = "policy_pending"

# Descriptive step labels from PR9 §4.6; definitions remain open (C01 D06–D14).
FAMILY_STEPS = {
    "reversal": ("meaningful_known_level", "sweep_or_reclaim", "opposite_displacement",
                 "qualifying_mss", "matching_retest_holds"),
    "continuation": ("meaningful_known_level", "decisive_displacement_break", "acceptance",
                     "retest_holds", "distinct_subsequent_micro_bos"),
}
INVALIDATION_PENDING = "invalidation criteria pending owner definition (C01 D14)"


def _withheld(reason: str, status: str = WITHHELD) -> dict[str, Any]:
    return {"status": status, "reason": reason}


def _fail_closed(reason: str, request_id: Any = None) -> dict[str, Any]:
    return {
        "report_version": REPORT_VERSION, "label": HEADER_LABEL,
        "informational": True, "actionable": False,
        "request_id": request_id, "status": UNAVAILABLE, "reason": reason,
        "source_ref": None, "sections": None,
    }


def _check_source(inputs: Mapping[str, Any]) -> tuple[dict | None, str | None]:
    """Return (validated snapshot, None) or (None, fail-closed reason)."""
    b01 = inputs.get("b01")
    if not isinstance(b01, Mapping):
        return None, "b01_envelope_missing"
    if b01.get("actionable") is not False:
        return None, "b01_envelope_not_informational"
    if b01.get("status") != "completed" or not isinstance(b01.get("result"), Mapping):
        return None, "b01_request_not_completed"
    pub = inputs.get("publication")
    if not isinstance(pub, Mapping) or type(pub.get("expired")) is not bool \
            or type(pub.get("provisional")) is not bool:
        return None, "publication_flags_missing_or_malformed"
    if pub["expired"]:
        return None, "publication_expired"
    if pub["provisional"]:
        return None, "publication_provisional"
    try:
        snap = validate_snapshot(inputs.get("snapshot"))
    except (ContractError, TypeError, KeyError, ValueError, AttributeError) as exc:
        return None, f"snapshot_invalid: {exc}"
    res = b01["result"]
    expected = inputs.get("expected_instrument")
    if expected is None or not same_metadata(snap["instrument"], expected):
        return None, "wrong_contract"
    contract = res.get("contract") or {}
    inst = snap["instrument"]
    if (contract.get("contract_id") != inst["contract_id"]
            or contract.get("rollover_id") != inst["rollover_id"]
            or list(res.get("contract_identity") or []) != list(identity(inst))):
        return None, "wrong_contract"
    for key, snap_key in (("snapshot_id", "snapshot_id"), ("session_id", "session_id"),
                          ("sequence", "sequence"), ("analysis_cutoff_utc", "as_of_utc")):
        if res.get(key) != snap[snap_key]:
            return None, f"b01_snapshot_mismatch:{key}"
    if res.get("trading_date") != snap["session_et"]["trading_date"]:
        return None, "b01_snapshot_mismatch:trading_date"
    return snap, None


def _structure(snap: Mapping[str, Any]) -> dict[str, Any]:
    rows = {}
    for tf in STRUCTURE_ORDER:
        if tf == "1d":
            rows[tf] = _withheld("daily structure requires a separately validated contract", UNAVAILABLE)
            continue
        obs = snap["timeframes"][tf]["structure"]
        if obs is None:
            rows[tf] = _withheld("no published structure observation", UNAVAILABLE)
        else:
            rows[tf] = {"status": "observed", "kind": obs["kind"], "description": obs["description"],
                        "evidence_id": obs["id"], "observed_at_utc": obs["observed_at_utc"],
                        "known_at_utc": obs["available_at_utc"], "completed": obs["completed"]}
    return {
        "frames": rows,
        "legacy_htf_aggregate": {"value": snap["htf_context"],
                                 "note": "legacy aggregate; not a session-bias recommendation"},
        # A CHoCH (or any single frame) never sets bias; hierarchy is C01 D02.
        "session_bias": _withheld("session bias withheld: C01 D02 hierarchy is approved, but protected structure and conflict detection are undefined; "
                                  "no frame, including a CHoCH, sets bias"),
    }


def _snr(snap: Mapping[str, Any], warmup: Mapping[str, Any] | None) -> dict[str, Any]:
    cutoff = snap["as_of_utc"]
    rows = {}
    for tf in SNR_ORDER:
        reading = snap["timeframes"][tf]["snr"]
        row: dict[str, Any] = {"timeframe": tf}
        if reading["availability"] != "available" or reading["completed"] is not True:
            row.update(status=UNAVAILABLE, availability=reading["availability"], value=None, direction=None,
                       reason="no completed observed reading")
        else:
            # Direction from the canonical unrounded value; formula is not recomputed.
            row.update(status="available", value=reading["value"], direction=snr_direction(reading["value"]),
                       change=reading["change"], slope=reading["slope"], candle_utc=reading["candle_utc"],
                       known_at_utc=reading["available_at_utc"], availability="available")
        if warmup is not None and not isinstance(warmup, Mapping):
            raise ContractError("warmup_snr malformed")
        if warmup and warmup.get(tf) is not None:
            try:
                other = validate_snr(warmup[tf], cutoff)
            except Exception:  # malformed independent reading: withhold the row
                other = None
            same = other is not None and all(other[k] == reading[k] for k in
                                             ("availability", "value", "candle_utc", "completed"))
            if not same:
                row = {"timeframe": tf, "status": WITHHELD, "value": None, "direction": None,
                       "reason": "snapshot and independent warmup readings disagree or are invalid"}
        rows[tf] = row
    return {"rows": rows, "order": list(SNR_ORDER),
            "thresholds": {"bullish": "> +1.25", "bearish": "< -1.25", "neutral": "inclusive otherwise"},
            "provisional_note": "provisional previews are excluded from this completed report"}


LEVEL_STATUSES = {"final", "developing"}  # allowlist; anything else is shown unavailable


def _sidecar_mismatch(snap: Mapping[str, Any], sidecar: Mapping[str, Any]) -> str | None:
    if not isinstance(sidecar, Mapping):
        return "contextual sidecar malformed"
    if (sidecar.get("session_id") != snap["session_id"]
            or not isinstance(sidecar.get("instrument"), Mapping)
            or not same_metadata(sidecar["instrument"], snap["instrument"])
            or sidecar.get("as_of_utc") is None
            or utc(sidecar["as_of_utc"], "sidecar") != utc(snap["as_of_utc"], "snapshot")):
        return "contextual sidecar identity/cutoff mismatch"
    if sidecar.get("trading_date") != snap["session_et"]["trading_date"]:
        return "contextual sidecar trading date mismatch"
    return None


def _valid_zone(item: Mapping[str, Any], instrument: Mapping[str, Any]) -> bool:
    """Finite, tick-aligned (live_contracts.zone), lower <= upper."""
    z = item.get("zone") if isinstance(item, Mapping) else None
    if not isinstance(z, Mapping):
        return False
    for k in ("lower", "upper"):
        v = z.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            return False
    try:
        zone(z, instrument, "report.zone")
    except ContractError:
        return False
    return True


def _levels(snap: Mapping[str, Any], sidecar: Mapping[str, Any] | None) -> dict[str, Any]:
    def all_unavailable(reason):
        return {"status": UNAVAILABLE, "reason": reason,
                "slots": {k: {"label": k, "status": UNAVAILABLE, "price": None, "reason": reason}
                          for k, _ in LEVEL_SLOTS}, "fresh": None, "previous_rth_date": None}
    if sidecar is None:
        return all_unavailable("contextual sidecar not supplied")
    bad = _sidecar_mismatch(snap, sidecar)
    if bad:
        return all_unavailable(bad)
    cutoff = utc(snap["as_of_utc"], "snapshot")
    levels = sidecar.get("levels")
    if not isinstance(levels, list):
        return all_unavailable("contextual levels malformed")
    by_id: dict[str, Any] = {}
    for item in levels:
        if not isinstance(item, Mapping) or not isinstance(item.get("label"), str):
            return all_unavailable("contextual level malformed")
        if item["label"] in by_id:
            return all_unavailable("duplicate contextual level label")
        if utc(item["available_at_utc"], "level") > cutoff:
            return all_unavailable("contextual level known after cutoff")
        by_id[item["label"]] = item
    readiness = sidecar.get("readiness") if isinstance(sidecar.get("readiness"), Mapping) else {}
    slots = {}
    for label, pair in LEVEL_SLOTS:
        ready = readiness.get(pair) if isinstance(readiness.get(pair), Mapping) else {}
        item = by_id.get(label)
        reason = None
        if item is None:
            reason = ready.get("reason") or "not published"
        elif item.get("status") not in LEVEL_STATUSES:
            reason = "unrecognized level status"
        elif not _valid_zone(item, snap["instrument"]):
            reason = "invalid level price (non-finite, off-tick, missing or inverted)"
        elif ready.get("start_utc") and utc(ready["start_utc"], "window") > cutoff:
            reason = "level window starts after cutoff"
        elif item["status"] == "final" and ready.get("end_utc") and utc(ready["end_utc"], "window") > cutoff:
            reason = "final level before its window ended"
        if reason is not None:
            slots[label] = {"label": label, "status": UNAVAILABLE, "price": None,
                            "reason": reason, "readiness": deepcopy(dict(ready))}
        else:
            slots[label] = {"label": label, "id": item["id"], "status": item["status"],
                            "price": item["zone"]["lower"], "known_at_utc": item["available_at_utc"],
                            "source": item["source"], "readiness": deepcopy(dict(ready))}
    return {"status": "available", "slots": slots, "fresh": sidecar.get("fresh"),
            "previous_rth_date": sidecar.get("previous_rth_date"),
            "trading_date": sidecar.get("trading_date")}


def _structure_levels(snap: Mapping[str, Any], sidecar: Mapping[str, Any] | None) -> dict[str, Any]:
    cutoff = utc(snap["as_of_utc"], "snapshot")

    def entry(item):
        return {"id": item["id"], "kind": item["kind"], "label": item["label"], "timeframe": item["timeframe"],
                "zone": deepcopy(item["zone"]), "source": item["source"], "status": item["status"],
                "known_at_utc": item["available_at_utc"]}
    selected: dict[str, Any] = {}
    mismatch = None if sidecar is None else _sidecar_mismatch(snap, sidecar)
    reasons = {} if sidecar is None or mismatch else dict(sidecar.get("structural_unavailable") or {})
    for key in ("support_resistance", "liquidity"):
        items = None if sidecar is None or mismatch else sidecar.get(key)
        if mismatch:
            selected[key] = _withheld(mismatch, UNAVAILABLE)
        elif items is None:
            selected[key] = _withheld(reasons.get(key) or reasons.get("structural") or "no authorized selection",
                                      UNAVAILABLE)
        elif not isinstance(items, list) or not all(isinstance(i, Mapping) for i in items):
            selected[key] = _withheld("selected structure malformed", UNAVAILABLE)
        elif any(utc(i["available_at_utc"], "structure") > cutoff for i in items):
            selected[key] = _withheld("selected structure known after cutoff", UNAVAILABLE)
        elif not all(_valid_zone(i, snap["instrument"]) for i in items):
            selected[key] = _withheld("selected structure has invalid zone", UNAVAILABLE)
        else:
            selected[key] = {"status": "selected", "items": [entry(i) for i in items]}  # [] = evaluated, none
    unranked = [dict(entry(i), note="unranked existing observation; not significant, not a target")
                for i in (snap["fair_value_gaps"] or [])]
    if snap["draw_on_liquidity"] is not None:
        unranked.append(dict(entry(snap["draw_on_liquidity"]),
                             note="legacy draw on liquidity; possible objective, not a target or guarantee"))
    return {"selected": selected, "unranked_observations": unranked,
            "significance": _withheld("significance ranking unresolved (C01 D04/D05)")}


def _scenarios(snap: Mapping[str, Any], stale: bool) -> list[dict[str, Any]]:
    lookup = {o["id"]: o for o in snap["observations"]}
    cutoff = utc(snap["as_of_utc"], "snapshot")
    out = []
    for slot_name, label in (("preferred_scenario", "A"), ("alternative_scenario", "B")):
        cand = snap[slot_name]
        if cand is None:
            continue
        item: dict[str, Any] = {"slot": f"Conditional observation {label}", "candidate_id": cand["id"],
                                "source_slot": slot_name, "status": WITHHELD}
        family = cand["family"] if cand["family"] in FAMILY_STEPS else None
        if stale:
            item["reason"] = "data quality: feed not fresh at cutoff (not a thesis invalidation)"
        elif family is None:
            item["reason"] = f"unsupported family {cand['family']!r}"
        else:
            # Location significance (D04) and every step definition (D06–D14) are
            # unresolved, so direction/hypothesis is withheld; steps are descriptive only.
            item["reason"] = ("hypothesis depends on unresolved owner decisions "
                              "(C01 D04 location significance, D06–D14 step definitions)")
            item["family"] = family
            item["steps"] = [{"step": s, "status": POLICY_PENDING, "evidence_ids": []}
                             for s in FAMILY_STEPS[family]]
        legacy = []
        for c in cand["confirmations"]:
            if c["status"] != "completed":
                continue
            ev = lookup.get(c["evidence_id"])
            if ev is None or not ev["completed"] or utc(ev["available_at_utc"], "evidence") > cutoff:
                continue
            legacy.append({"label": "legacy transition observed", "legacy_check": c["id"],
                           "description": c["description"], "evidence_id": ev["id"],
                           "available_at_utc": ev["available_at_utc"]})
        item["legacy_observations"] = legacy
        item["invalidation"] = {"criteria": INVALIDATION_PENDING,
                                "legacy_text_unverified": list(cand["invalidation_conditions"])}
        out.append(item)
    return out


def build_scenario_report(inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Return a detached informational report; never raises on bad inputs (fails closed)."""
    if not isinstance(inputs, Mapping):
        return _fail_closed("inputs_missing")
    b01 = inputs.get("b01")
    request_id = b01.get("request_id") if isinstance(b01, Mapping) else None
    try:
        return _build(inputs, request_id)
    except Exception as exc:  # boundary: any malformed input fails closed, never raises
        return _fail_closed(f"malformed_input: {type(exc).__name__}", request_id)


def _build(inputs: Mapping[str, Any], request_id: Any) -> dict[str, Any]:
    snap, reason = _check_source(inputs)
    if snap is None:
        return _fail_closed(reason, request_id)
    sidecar = inputs.get("contextual_levels")
    if sidecar is not None and not isinstance(sidecar, Mapping):
        return _fail_closed("contextual_levels_malformed", request_id)
    warmup = inputs.get("warmup_snr")
    if warmup is not None and not isinstance(warmup, Mapping):
        return _fail_closed("warmup_snr_malformed", request_id)
    stale = snap["feed"]["freshness"] != "fresh"
    warnings = ["feed_not_fresh_at_cutoff"] if stale else []
    report = {
            "report_version": REPORT_VERSION, "label": HEADER_LABEL,
            "informational": True, "actionable": False,
            "request_id": request_id, "status": "completed_as_of",
            "reason": None, "warnings": warnings,
            "source_ref": {
                "snapshot_id": snap["snapshot_id"], "session_id": snap["session_id"],
                "sequence": snap["sequence"], "trading_date": snap["session_et"]["trading_date"],
                "analysis_cutoff_utc": snap["as_of_utc"], "analysis_at_utc": snap["analysis_at_utc"],
                "contract": {k: snap["instrument"][k] for k in
                             ("symbol", "contract_id", "contract_name", "rollover_id", "data_source")},
                "analysis_origin": snap["provenance"]["analysis_origin"],
                "dataset_id": snap["provenance"]["dataset_id"],
            },
            "sections": {
                "higher_timeframe_context": _structure(snap),
                "signed_snr": _snr(snap, warmup),
                "momentum": {"ltf_momentum": snap["ltf_momentum"], "legacy_alignment": snap["alignment"],
                             "note": "legacy HTF-aggregate vs 1m alignment; not group SNR alignment, "
                                     "not a direction or veto"},
                "session_levels": _levels(snap, sidecar),
                "significant_structure": _structure_levels(snap, sidecar),
                "scenarios": _scenarios(snap, stale),
                "ranking": _withheld("scenario ranking unresolved (C01 D11); no preference implied"),
                "entry_stop_targets": _withheld("suppressed in MVP1 report (C01 D15–D17/D28)"),
            },
    }
    return deepcopy(report)
