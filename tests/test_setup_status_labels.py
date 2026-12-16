import pytest

from live_setup_state import CONTINUATION_STATES, REVERSAL_STATES
from setup_status_labels import HOLD_OFF, READY, STAND_DOWN, STALE, status_label


def _record(family, state, direction="long"):
    return {"setup_family": family, "current_state": state, "direction": direction}


@pytest.mark.parametrize("family,states", [("reversal", REVERSAL_STATES), ("continuation", CONTINUATION_STATES)])
def test_only_entry_valid_is_ready(family, states):
    for state in states:
        label = status_label(_record(family, state))["label"]
        if state == "ENTRY_VALID":
            assert label == READY
        elif state == "INVALIDATED":
            assert label == STAND_DOWN
        else:
            assert label == HOLD_OFF


@pytest.mark.parametrize("family,states", [("reversal", REVERSAL_STATES), ("continuation", CONTINUATION_STATES)])
def test_every_hold_off_state_says_what_it_waits_for(family, states):
    for state in states:
        if state in {"ENTRY_VALID", "INVALIDATED"}:
            continue
        result = status_label(_record(family, state))
        assert result["waiting_for"]
        assert result["reminder"]


def test_stale_feed_never_ready():
    result = status_label(_record("reversal", "ENTRY_VALID"), feed_stale=True)
    assert result["label"] == STALE


def test_unknown_state_fails_closed():
    assert status_label(_record("reversal", "SOMETHING_NEW"))["label"] == HOLD_OFF
    assert status_label(_record("mystery", "ENTRY_VALID"))["label"] == READY  # terminal state is family-independent
    assert status_label({})["label"] == HOLD_OFF


def test_retest_pending_blocks_early_entry():
    result = status_label(_record("reversal", "WAIT_RETEST", "short"))
    assert result["label"] == HOLD_OFF
    assert "retest" in result["waiting_for"]
    assert "SHORT" in result["headline"]
