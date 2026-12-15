"""Display-only contextual publication; never modifies the canonical snapshot."""
from copy import deepcopy

from src.independent_chart_levels import calculate_chart_levels, PAIRS, DRAWABLE
from src.live_contracts import (
    canonical_bytes, utc, validate_snapshot, validate_feed, validate_candle_series,
    validate_drawing, stable_drawing_id, level, require,
)


def publish_contextual_levels(snapshot, candles, *, market_feed, sessions_config,
                              approved_closures=(), selected_ids=None):
    """Build a detached sidecar for the same atomic publication as snapshot.

    market_feed is the real observation feed evaluated at snapshot.as_of_utc,
    not the strategy-gated snapshot.feed. Caller owns liveness/expiry and must
    omit the sidecar if no same-cutoff canonical snapshot exists.
    """
    s = validate_snapshot(snapshot)
    cutoff = s["as_of_utc"]
    inst = s["instrument"]
    f = validate_feed(market_feed, cutoff)
    bars = list(candles)
    validate_candle_series(bars, inst, "1m", cutoff)
    last = bars[-1] if bars else None
    require(canonical_bytes(last) == canonical_bytes(s["last_completed_candle"]),
            "contextual", "base prefix does not match snapshot")
    age = (utc(cutoff, "cutoff") - utc(last["close_utc"], "close")).total_seconds() if last else None
    require(age == f["completed_age_seconds"], "contextual", "market feed completed age mismatch")
    if bars:
        receipt = max(utc(b["received_at_utc"], "receipt") for b in bars)
        require(f["last_received_utc"] is not None and
                receipt <= utc(f["last_received_utc"], "feed receipt"),
                "contextual", "market feed predates visible bars")
    r = calculate_chart_levels(
        bars, instrument=inst, session_id=s["session_id"], as_of_utc=cutoff,
        sessions_config=sessions_config, feed=f, approved_closures=approved_closures,
        validated_context=s if selected_ids is not None else None, selected_ids=selected_ids)
    require(r["trading_date"] == s["session_et"]["trading_date"],
            "contextual", "trading date mismatch")
    entries = []
    drawings = {d["id"]: d for d in r["drawings"]}
    seen = set()
    for category in ("levels", "liquidity", "support_resistance"):
        for item in r[category] or []:
            level(item, inst, cutoff, "contextual.level")
            if item["status"] not in DRAWABLE:
                continue
            dtype = "horizontal_line" if item["zone"]["lower"] == item["zone"]["upper"] else "zone"
            key = stable_drawing_id(inst, s["session_id"], item["id"], dtype)
            drawing = validate_drawing(drawings[key], inst, cutoff)
            require(drawing["scenario_id"] is None and
                    drawing["status"] == ("active" if r["fresh"] else "stale"),
                    "contextual", "drawing freshness or ownership mismatch")
            require(key not in seen, "contextual", "duplicate drawing")
            seen.add(key)
            entries.append({"category": category, "level": item, "drawing": drawing})
    require(seen == drawings.keys(), "contextual", "unpaired drawing")
    for name, labels in PAIRS.items():
        report = r["readiness"][name]
        actual = [e["level"]["label"] for e in entries if e["category"] == "levels"
                  and e["level"]["label"] in labels]
        require(actual == (list(labels) if report["status"] in ("final", "developing") else []),
                "contextual", "readiness and level pair disagree")
    # All values are detached JSON; this is intentionally not a schema change.
    return deepcopy(dict(version=1, snapshot_id=s["snapshot_id"], session_id=s["session_id"],
        instrument=inst, as_of_utc=cutoff, trading_date=r["trading_date"],
        previous_rth_date=r["previous_rth_date"], market_feed=f,
        last_completed_utc=last["close_utc"] if last else None, fresh=r["fresh"],
        readiness=r["readiness"], entries=entries,
        structural_unavailable=r["structural_unavailable"]))
