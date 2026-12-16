import pytest

from live_setup_state import CONTINUATION_STATES, REVERSAL_STATES
from setup_status_labels import HOLD_OFF, READY, STAND_DOWN, STALE, status_label

SID = "scenario-abc"
PRE_ENTRY = {"reversal": "RETEST_HOLDS", "continuation": "MICRO_BOS"}
FAMILIES = [("reversal", REVERSAL_STATES), ("continuation", CONTINUATION_STATES)]


def _record(family, state, direction="long", previous=None, scenario_id=SID):
    if previous is None and state == "ENTRY_VALID":
        previous = PRE_ENTRY.get(family)
    return {
        "setup_family": family,
        "current_state": state,
        "previous_state": previous,
        "direction": direction,
        "scenario_id": scenario_id,
    }


def _label(record, **kw):
    kw.setdefault("feed_fresh", True)
    kw.setdefault("expected_scenario_id", SID)
    return status_label(record, **kw)


@pytest.mark.parametrize("family,states", FAMILIES)
def test_only_valid_entry_valid_is_ready(family, states):
    for state in states:
        label = _label(_record(family, state))["label"]
        if state == "ENTRY_VALID":
            assert label == READY
        elif state == "INVALIDATED":
            assert label == STAND_DOWN
        else:
            assert label == HOLD_OFF


@pytest.mark.parametrize("family,states", FAMILIES)
def test_every_hold_off_state_says_what_it_waits_for(family, states):
    for state in states:
        if state in {"ENTRY_VALID", "INVALIDATED"}:
            continue
        result = _label(_record(family, state))
        assert result["waiting_for"] and result["reminder"]


@pytest.mark.parametrize("short_family", ["", None, "mystery", "REVERSAL", 5])
def test_unknown_family_never_ready(short_family):
    record = _record("reversal", "ENTRY_VALID", previous="RETEST_HOLDS")
    record["setup_family"] = short_family
    assert _label(record)["label"] != READY


@pytest.mark.parametrize("bad_direction", [None, "", "LONG", "up", "both", 1])
def test_unknown_or_invalid_direction_never_ready(bad_direction):
    for family, _ in FAMILIES:
        record = _record(family, "ENTRY_VALID")
        record["direction"] = bad_direction
        assert _label(record)["label"] != READY


@pytest.mark.parametrize("fresh", [None, False, 1, "true", "yes"])
def test_missing_or_unverified_freshness_fails_closed(fresh):
    for family, _ in FAMILIES:
        result = status_label(_record(family, "ENTRY_VALID"), feed_fresh=fresh, expected_scenario_id=SID)
        assert result["label"] == STALE


def test_freshness_omitted_fails_closed():
    assert status_label(_record("reversal", "ENTRY_VALID"), expected_scenario_id=SID)["label"] == STALE


@pytest.mark.parametrize("expected", [None, "", "other-id"])
def test_scenario_identity_must_match(expected):
    result = status_label(_record("reversal", "ENTRY_VALID"), feed_fresh=True, expected_scenario_id=expected)
    assert result["label"] != READY


@pytest.mark.parametrize("record_id", [None, "", 7])
def test_missing_record_identity_never_ready(record_id):
    result = _label(_record("reversal", "ENTRY_VALID", scenario_id=record_id))
    assert result["label"] != READY


@pytest.mark.parametrize("family,_", FAMILIES)
def test_entry_valid_requires_full_sequence(family, _):
    for previous in [None, "ARMED", "WAIT_RETEST", "INVALIDATED"]:
        record = _record(family, "ENTRY_VALID", previous=previous)
        record["previous_state"] = previous
        assert _label(record)["label"] != READY


def test_continuation_does_not_accept_reversal_predecessor():
    record = _record("continuation", "ENTRY_VALID", previous="RETEST_HOLDS")
    assert _label(record)["label"] != READY


def test_state_from_other_family_never_ready():
    record = _record("reversal", "MICRO_BOS")
    assert _label(record)["label"] == HOLD_OFF
    record = _record("continuation", "MSS_CONFIRMED")
    assert _label(record)["label"] == HOLD_OFF


@pytest.mark.parametrize("record", [None, {}, [], "x"])
def test_invalid_record_never_ready(record):
    assert status_label(record, feed_fresh=True, expected_scenario_id=SID)["label"] != READY
    assert status_label(record)["label"] != READY


def test_retest_pending_blocks_early_entry():
    result = _label(_record("reversal", "WAIT_RETEST", "short"))
    assert result["label"] == HOLD_OFF
    assert "retest" in result["waiting_for"]
    assert "SHORT" in result["headline"]


def test_does_not_mutate_record():
    record = _record("reversal", "ENTRY_VALID")
    snapshot = dict(record)
    _label(record)
    assert record == snapshot
