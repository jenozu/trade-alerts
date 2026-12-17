"""Runtime-only contextual seam. No feed acquisition, SNR or strategy rules."""
from copy import deepcopy
from datetime import timezone
from src.live_contracts import (
    utc, validate_feed, require, stable_drawing_id, source_namespace,
)
from src.contextual_publication import publish_contextual_levels
from src.independent_chart_levels import PAIRS

OWNED_ALIASES = {"pdh", "pdl", "pmh", "pml", "onh", "onl", "loh", "lol",
                 *(label for pair in PAIRS.values() for label in pair)}


def observation_feed(view, snapshot, *, mode):
    """Validate health at source cutoff, re-evaluate ages at snapshot cutoff.

    Real/mock health is never synthesized. Synthetic source's minimal health
    has no event clock; derive its receipt only from actual fixture records.
    A nonfresh feed is never promoted. Live requires its existing receipt lease.
    """
    raw = deepcopy(view["feed"])
    source_at = utc(view["as_of_utc"], "context.source_cutoff")
    at = utc(snapshot["as_of_utc"], "context.snapshot_cutoff")
    require(at >= source_at, "context", "publication precedes observation")
    last = snapshot["last_completed_candle"]
    close = utc(last["close_utc"], "context.close") if last else None
    if mode == "synthetic" and "last_received_utc" not in raw:
        require(source_namespace(snapshot["instrument"]) == "synthetic",
                "context", "synthetic feed normalization forbidden")
        known = view["completed"] + ([view["provisional"]] if view["provisional"] else [])
        receipt = max((utc(c["received_at_utc"], "context.receipt") for c in known), default=None)
        raw.update(last_received_utc=receipt.isoformat() if receipt else None,
                   age_seconds=(source_at-receipt).total_seconds() if receipt else None,
                   completed_age_seconds=(source_at-close).total_seconds() if close else None,
                   warnings=[])
    f = validate_feed(raw, source_at.isoformat())
    require(f["completed_age_seconds"] == ((source_at-close).total_seconds() if close else None),
            "context", "observation completed age mismatch")
    receipt = utc(f["last_received_utc"], "context.receipt") if f["last_received_utc"] else None
    f["age_seconds"] = (at-receipt).total_seconds() if receipt else None
    f["completed_age_seconds"] = (at-close).total_seconds() if close else None
    bound = f["max_completed_age_seconds"]
    deadline = view.get("provider_expires_utc")
    if f["freshness"] == "fresh":
        reason = None
        if not last or bound is None or f["completed_age_seconds"] > bound:
            reason = "completed_bar_expired_at_publication"
        elif mode == "live" and (deadline is None or at >= utc(deadline, "context.deadline")):
            reason = "trade_receipt_expired_at_publication"
        elif mode == "mock" and at > source_at:
            # Mock health has no receipt deadline in the view. Do not assume
            # it remains fresh beyond its verified virtual observation cutoff.
            reason = "mock_observation_cutoff_advanced"
        if reason:
            f.update(freshness="stale", reason=reason)
    return validate_feed(f, at.isoformat())


def selected_structural_ids(snapshot):
    """Reuse only existing active context drawings, not a significance algorithm.

    Legacy session-derived registry aliases are owned by the independent pairs;
    omit those aliases rather than rendering a second copy of the same level.
    """
    if snapshot["feed"]["freshness"] != "fresh":
        return None
    active = {d["id"] for d in snapshot["drawings"]
              if d["scenario_id"] is None and d["status"] == "active"}
    result = {}
    for category in ("liquidity", "support_resistance"):
        items = snapshot[category]
        if items is None:
            continue
        result[category] = []
        for l in items:
            if (category == "liquidity" and l["source"] == "legacy.liquidity_registry"
                    and l["label"] in OWNED_ALIASES):
                continue
            dtype = "horizontal_line" if l["zone"]["lower"] == l["zone"]["upper"] else "zone"
            if stable_drawing_id(snapshot["instrument"], snapshot["session_id"], l["id"], dtype) in active:
                result[category].append(l["id"])
    return result or None


def contextual_display(snapshot, prefix, view, *, mode, sessions, approved):
    feed = observation_feed(view, snapshot, mode=mode)
    require(feed["max_completed_age_seconds"] == snapshot["feed"]["max_completed_age_seconds"],
            "context", "observation and snapshot freshness bounds differ")
    return publish_contextual_levels(snapshot, prefix, market_feed=feed,
        sessions_config=sessions, approved_closures=approved,
        selected_ids=selected_structural_ids(snapshot))


def diagnostic_only_feed(feed):
    """Known provider history-coverage degradation may expose stale diagnostics.

    Never promote degraded health, never permit correction/mismatch/other
    integrity failures, and never run strategy or aggregation on this path.
    """
    warnings = set(feed.get("warnings", ()))
    return (feed.get("connection") == "connected"
            and feed.get("freshness") == "degraded"
            and feed.get("reason") == "completed_history_integrity"
            and bool(warnings & {"unclassified_candle_gaps", "warmup_insufficient"})
            and warnings <= {"unclassified_candle_gaps", "warmup_insufficient"})
