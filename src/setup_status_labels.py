"""Plain-language status labels for a live setup scenario.

Read-only translation of the existing ``live_setup_state`` record into a
dashboard label. It never advances a state, never reads market data and never
generates a trade signal. Only ``ENTRY_VALID`` maps to READY; every other state
maps to HOLD_OFF (or STAND_DOWN / STALE) with the single thing being waited for.

This is a discipline aid, not a signal. The repository's release verdict
remains NO-GO for live reliance.
"""
from __future__ import annotations

from typing import Any, Mapping

READY = "READY"
HOLD_OFF = "HOLD_OFF"
STAND_DOWN = "STAND_DOWN"
STALE = "STALE"

# state -> (what we are waiting for next)
_WAITING_FOR = {
    "reversal": {
        "ARMED": "price to reach the planned liquidity level",
        "LIQUIDITY_REACHED": "a liquidity sweep",
        "SWEEP_CONFIRMED": "displacement away from the sweep",
        "DISPLACEMENT_CONFIRMED": "a market structure shift (MSS/CHoCH)",
        "MSS_CONFIRMED": "price to pull back into the retest zone",
        "WAIT_RETEST": "the retest to hold",
        "RETEST_HOLDS": "the confirmation sequence to complete",
    },
    "continuation": {
        "ARMED": "price to reach the planned level",
        "LEVEL_REACHED": "a displacement break of the level",
        "DISPLACEMENT_BREAK": "acceptance beyond the level",
        "ACCEPTANCE": "price to pull back into the retest zone",
        "WAIT_RETEST": "the retest to hold",
        "RETEST_HOLDS": "a distinct micro break of structure",
        "MICRO_BOS": "the confirmation sequence to complete",
    },
}

# Early-entry reminder shown for every HOLD_OFF state.
_REMINDER = "No entry until the retest has held and the sequence is complete."


def status_label(record: Mapping[str, Any], *, feed_stale: bool = False) -> dict[str, Any]:
    """Return ``{"label", "state", "headline", "waiting_for", "reminder"}``.

    ``record`` is a scenario record from ``live_setup_state``. ``feed_stale``
    should be True when the latest alert was STALE FEED or freshness is bad:
    stale data never produces READY.
    """
    state = str(record.get("current_state", ""))
    family = str(record.get("setup_family", ""))
    direction = str(record.get("direction", ""))
    side = direction.upper() if direction in {"long", "short"} else "UNKNOWN"

    if feed_stale:
        return _out(STALE, state, "Data is stale. Do nothing.", "a fresh feed")
    if state == "INVALIDATED":
        return _out(STAND_DOWN, state, f"{side} setup invalidated. Stand down.", "a new scenario")
    if state == "ENTRY_VALID":
        return {
            "label": READY,
            "state": state,
            "headline": f"{side} entry conditions met.",
            "waiting_for": None,
            "reminder": "Use the planned stop and target. Do not enter early or exit early.",
        }
    waiting = _WAITING_FOR.get(family, {}).get(state)
    if waiting is None:
        # Unknown state or family: fail closed, never READY.
        return _out(HOLD_OFF, state, "Unrecognised state. Hold off.", "a recognised setup state")
    return _out(HOLD_OFF, state, f"Hold off ({side}). Waiting for {waiting}.", waiting)


def _out(label: str, state: str, headline: str, waiting_for: str) -> dict[str, Any]:
    return {
        "label": label,
        "state": state,
        "headline": headline,
        "waiting_for": waiting_for,
        "reminder": _REMINDER if label == HOLD_OFF else None,
    }
