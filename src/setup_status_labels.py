"""Plain-language status labels for a live setup scenario (deferred to MVP 2).

Read-only translation of an existing ``live_setup_state`` record into a label.
It never advances a state, never reads market data, never changes the strategy
confirmation sequence and is not wired into the dashboard.

Fail-closed contract: READY is returned only when ALL of these hold:
  * the setup family is a known family;
  * the direction is exactly "long" or "short";
  * the scenario identity is present and equals the caller-supplied
    ``expected_scenario_id``;
  * the caller explicitly asserts ``feed_fresh is True``;
  * the current state is ENTRY_VALID and was reached from the family's final
    confirmation state (the existing sequence is preserved, not re-implemented).
Anything missing, unknown or unverified yields STALE, HOLD_OFF or STAND_DOWN,
never READY. This is a discipline aid, not a signal; release verdict remains
NO-GO for live reliance.
"""
from __future__ import annotations

from typing import Any, Mapping

from live_setup_state import CONTINUATION_STATES, REVERSAL_STATES

READY = "READY"
HOLD_OFF = "HOLD_OFF"
STAND_DOWN = "STAND_DOWN"
STALE = "STALE"

_FAMILY_STATES = {"reversal": REVERSAL_STATES, "continuation": CONTINUATION_STATES}
# State that must immediately precede ENTRY_VALID (from the existing sequence).
_PRE_ENTRY_STATE = {"reversal": "RETEST_HOLDS", "continuation": "MICRO_BOS"}
_DIRECTIONS = ("long", "short")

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

_REMINDER = "No entry until the retest has held and the sequence is complete."


def status_label(
    record: Mapping[str, Any] | None,
    *,
    feed_fresh: bool | None = None,
    expected_scenario_id: str | None = None,
) -> dict[str, Any]:
    """Return ``{"label", "state", "headline", "waiting_for", "reminder"}``.

    ``feed_fresh`` must be exactly ``True`` for any label other than STALE;
    ``None`` (missing) or ``False`` fails closed to STALE. ``expected_scenario_id``
    is the identity the caller expects this record to carry.
    """
    if not isinstance(record, Mapping):
        return _out(STALE if feed_fresh is not True else HOLD_OFF, "", "No valid scenario. Do nothing.", "a valid scenario")
    state = str(record.get("current_state", ""))
    family = record.get("setup_family")
    direction = record.get("direction")

    if feed_fresh is not True:
        return _out(STALE, state, "Feed freshness not verified. Do nothing.", "a verified fresh feed")

    side = direction.upper() if direction in _DIRECTIONS else "UNKNOWN"
    states = _FAMILY_STATES.get(family) if isinstance(family, str) else None
    if states is None or direction not in _DIRECTIONS or state not in states:
        return _out(HOLD_OFF, state, "Unrecognised setup. Hold off.", "a recognised setup")

    if state == "INVALIDATED":
        return _out(STAND_DOWN, state, f"{side} setup invalidated. Stand down.", "a new scenario")

    if state == "ENTRY_VALID":
        if not _identity_ok(record, expected_scenario_id):
            return _out(HOLD_OFF, state, "Scenario identity not verified. Hold off.", "a verified scenario identity")
        if record.get("previous_state") != _PRE_ENTRY_STATE[family]:
            return _out(HOLD_OFF, state, "Entry state not reached through the full sequence. Hold off.", "the full confirmation sequence")
        return {
            "label": READY,
            "state": state,
            "headline": f"{side} entry conditions met.",
            "waiting_for": None,
            "reminder": "Use the planned stop and target. Do not enter early or exit early.",
        }

    waiting = _WAITING_FOR[family][state]
    return _out(HOLD_OFF, state, f"Hold off ({side}). Waiting for {waiting}.", waiting)


def _identity_ok(record: Mapping[str, Any], expected: str | None) -> bool:
    actual = record.get("scenario_id")
    return (
        isinstance(actual, str) and bool(actual)
        and isinstance(expected, str) and bool(expected)
        and actual == expected
    )


def _out(label: str, state: str, headline: str, waiting_for: str) -> dict[str, Any]:
    return {
        "label": label,
        "state": state,
        "headline": headline,
        "waiting_for": waiting_for,
        "reminder": _REMINDER if label == HOLD_OFF else None,
    }
