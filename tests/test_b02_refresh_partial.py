"""B02: refresh reports completed by context-first snapshots are labelled partial."""
import copy
from datetime import timedelta

from src.live_first_analysis import CONTEXT_FIRST_WARNING
from tests.test_premarket_refresh_service import T0, pub, setup, snap


def partial(seq, at):
    s = snap(seq, at)
    s.update(setup_state="NO ANALYSIS", preferred_scenario=None, alternative_scenario=None, drawings=[],
             htf_context=None, ltf_momentum=None, alignment=None, levels=None, liquidity=None,
             fair_value_gaps=None, support_resistance=None, draw_on_liquidity=None, observations=[])
    s["warnings"] = list(s["warnings"]) + [CONTEXT_FIRST_WARNING]
    return s


def revision_of(parent, seq, at):
    s = snap(seq, at)
    s.update(revision=parent["revision"] + 1, supersedes_id=parent["snapshot_id"], as_of_utc=parent["as_of_utc"],
             session_et=copy.deepcopy(parent["session_et"]))
    return s


def test_context_first_snapshot_completes_a_clearly_partial_non_actionable_report():
    clock, svc = setup()
    r, _ = svc.request(pub(snap(2, T0 - timedelta(seconds=1))))
    assert svc.has_pending()
    clock.advance(2)
    svc.tick(pub(partial(3, clock()), status="context_ready_analysis_pending"))
    done = svc.get(r["request_id"], None)
    assert done["status"] == "completed" and done["actionable"] is False
    assert done["result"]["report_scope"] == "partial_independent_context"
    assert done["result"]["strategy_analysis"] == "pending"
    assert done["result"]["setup_state"] == "NO ANALYSIS"
    assert not svc.has_pending()


def test_full_revision_after_partial_does_not_change_the_completed_report():
    clock, svc = setup()
    r, _ = svc.request(pub(snap(2, T0 - timedelta(seconds=1))))
    clock.advance(2)
    a = partial(3, clock())
    svc.tick(pub(a, status="context_ready_analysis_pending"))
    first = svc.get(r["request_id"], None)
    clock.advance(10)
    svc.tick(pub(revision_of(a, 4, clock())))
    assert svc.get(r["request_id"], None) == first


def test_full_revision_whose_parent_is_not_the_baseline_completes_a_full_report():
    # Both stages published between two checks: the request sees only the revision.
    clock, svc = setup()
    r, _ = svc.request(pub(snap(2, T0 - timedelta(seconds=1))))
    clock.advance(2)
    a = partial(3, clock())
    clock.advance(10)
    svc.tick(pub(revision_of(a, 4, clock())))
    done = svc.get(r["request_id"], None)
    assert done["status"] == "completed"
    assert done["result"]["report_scope"] == "full_analysis" and done["result"]["strategy_analysis"] == "completed"
    assert done["actionable"] is False


def test_partial_snapshot_from_another_session_is_still_rejected():
    clock, svc = setup()
    r, _ = svc.request(pub(snap(2, T0 - timedelta(seconds=1))))
    clock.advance(2)
    other = partial(3, clock()); other.update(session_id="synthetic:other", snapshot_id="synthetic:other:3")
    svc.tick(pub(other))
    rec = svc.get(r["request_id"], None)
    assert rec["status"] == "pending" and rec["last_rejection"] == "session_or_contract_changed"


def test_baseline_that_is_a_full_revision_accepts_the_next_snapshots():
    """Found by the B02 refresh benchmark: a revision baseline's own parent is never
    in the two-item continuity window and must not reject valid successors."""
    clock, svc = setup()
    a = partial(2, T0 - timedelta(seconds=5))
    full = revision_of(a, 3, T0 - timedelta(seconds=1))
    r, _ = svc.request(pub(full))
    clock.advance(2)
    svc.tick(pub(partial(4, clock()), status="context_ready_analysis_pending"))
    assert svc.get(r["request_id"], None)["status"] == "completed"
    clock2, svc2 = setup()
    r2, _ = svc2.request(pub(full))
    clock2.advance(2)
    a5 = partial(5, clock2())
    clock2.advance(3)
    svc2.tick(pub(revision_of(a5, 6, clock2())))
    done = svc2.get(r2["request_id"], None)
    assert done["status"] == "completed" and done["result"]["report_scope"] == "full_analysis"
