"""B02: independent SNR/context publication before the full strategy.

Synthetic source only. The full strategy runs on the orchestrator's worker; the
runtime thread publishes a fresh canonical NO ANALYSIS context-first snapshot
which the full result supersedes as a same-cutoff revision.
"""
import time

import pytest

from src.live_contracts import TIMEFRAMES, ContractError, validate_snapshot_sequence
from src.live_first_analysis import CONTEXT_FIRST_WARNING, is_context_first
from src.live_first_runtime import CONTEXT_FIRST_STATUS, Orchestrator, Publication
from src.live_first_sources import Synthetic


def wait_idle(o, timeout=600):
    end = time.monotonic() + timeout
    while o.strategy_busy():
        assert time.monotonic() < end, "strategy worker did not finish"
        time.sleep(0.05)


def runtime(*, aligned=False, **kw):
    """aligned=True starts on a minute boundary so the next step is preview-only."""
    src = Synthetic(); src.step()
    if aligned: src.step()
    pub = Publication(lease_seconds=3600)  # long lease: these tests are not about expiry
    o = Orchestrator("synthetic", approved_gaps=src.gaps, publication=pub, background_strategy=True, **kw)
    return src, pub, o


def step_until(src, predicate):
    before = len(src.completed); src.step()
    assert predicate(before, len(src.completed)), "unexpected synthetic step"


def test_context_first_is_published_then_revised_by_full_strategy_at_same_cutoff():
    src, pub, o = runtime()
    started = time.perf_counter()
    o.consume(src.view())
    context_seconds = time.perf_counter() - started
    a = pub.get()
    s = a["bundle"]["snapshot"]
    assert a["status"] == CONTEXT_FIRST_STATUS
    assert a["display"]["analysis_stage"] == "context_first"
    assert is_context_first(s) and CONTEXT_FIRST_WARNING in s["warnings"]
    assert s["setup_state"] == "NO ANALYSIS" and s["preferred_scenario"] is None and s["drawings"] == []
    assert s["feed"]["freshness"] == "fresh" and s["revision"] == 0
    # All six signed SNR readings are available without the strategy.
    assert all(s["timeframes"][tf]["snr"]["availability"] == "available" for tf in TIMEFRAMES)
    assert a["display"]["contextual_levels"]["fresh"] is True
    assert o.strategy_busy()  # the strategy is still computing when context is visible
    print(f"context-first publication {context_seconds:.2f}s")

    wait_idle(o)
    b = pub.get()
    f = b["bundle"]["snapshot"]
    assert b["status"] == "ready" and b["display"]["analysis_stage"] == "full"
    assert f["revision"] == 1 and f["supersedes_id"] == s["snapshot_id"]
    assert f["as_of_utc"] == s["as_of_utc"] and f["sequence"] == s["sequence"] + 1
    assert not is_context_first(f)
    for tf in TIMEFRAMES:  # identical inputs: identical signed SNR in both stages
        assert f["timeframes"][tf]["snr"] == s["timeframes"][tf]["snr"]
    validate_snapshot_sequence(list(o.engine.history))
    assert o.stats["context_first"] == 1 and o.stats["strategy_published"] == 1

    # Only the context-first snapshot immediately preceding may be revised.
    with pytest.raises(ContractError):
        o.engine.prepare(src.view()["completed"], as_of_utc=f["as_of_utc"], revises=f["snapshot_id"])
    o.close_worker()


def test_full_result_never_overwrites_a_later_block():
    src, pub, o = runtime()
    o.consume(src.view())
    assert o.strategy_busy()
    o.block("feed_unhealthy")
    wait_idle(o)
    assert pub.get() == dict(mode="synthetic", status="feed_unhealthy", bundle=None)
    assert o.stats["strategy_published"] == 0 and o.stats["strategy_superseded"] == 1
    o.close_worker()


def test_new_completed_bar_supersedes_running_strategy_without_mixing_cutoffs():
    src, pub, o = runtime()
    o.consume(src.view())
    first = pub.get()["bundle"]["snapshot"]
    step_until(src, lambda before, after: after > before)
    o.consume(src.view())
    second = pub.get()
    assert second["status"] == CONTEXT_FIRST_STATUS  # new context did not wait for the strategy
    a1 = second["bundle"]["snapshot"]
    assert a1["as_of_utc"] > first["as_of_utc"]
    wait_idle(o)
    final = pub.get()["bundle"]["snapshot"]
    assert final["supersedes_id"] == a1["snapshot_id"] and final["as_of_utc"] == a1["as_of_utc"]
    assert o.stats["strategy_superseded"] >= 1 and o.stats["strategy_published"] == 1
    validate_snapshot_sequence(list(o.engine.history))
    o.close_worker()


def test_preview_only_change_is_deferred_while_busy_and_never_renews_the_lease():
    src, pub, o = runtime(aligned=True)
    o.consume(src.view())
    leased_at = pub.at
    step_until(src, lambda before, after: after == before)
    o.consume(src.view())
    assert o.stats["skipped_busy"] == 1
    assert pub.at == leased_at  # original lease retained, not renewed
    assert pub.get()["status"] in (CONTEXT_FIRST_STATUS, "ready")
    wait_idle(o)
    o.close_worker()


def test_pending_manual_refresh_gets_context_first_on_new_evidence():
    wanted = [False]
    src, pub, o = runtime(aligned=True, partial_requested=lambda: wanted[0])
    o.consume(src.view()); wait_idle(o)
    assert pub.get()["display"]["analysis_stage"] == "full"
    step_until(src, lambda before, after: after == before)  # preview-only evidence
    wanted[0] = True
    o.consume(src.view())
    assert pub.get()["status"] == CONTEXT_FIRST_STATUS
    wait_idle(o)
    assert pub.get()["display"]["analysis_stage"] == "full"
    validate_snapshot_sequence(list(o.engine.history))
    o.close_worker()


def test_late_strategy_result_is_withheld_not_published(monkeypatch):
    src, pub, o = runtime()
    real = o._envelope
    def expired(s, job, *, stage):
        # Simulates an original receipt/completed deadline passing during the
        # strategy computation (the live check in _envelope returns None).
        return None if stage == "full" else real(s, job, stage=stage)
    monkeypatch.setattr(o, "_envelope", expired)
    o.consume(src.view())
    partial = pub.get()
    wait_idle(o)
    assert o.stats["strategy_withheld_expired"] == 1 and o.stats["strategy_published"] == 0
    assert pub.get()["bundle"]["snapshot"]["snapshot_id"] == partial["bundle"]["snapshot"]["snapshot_id"]
    assert pub.at == pub.at and pub.get()["status"] == CONTEXT_FIRST_STATUS
    o.close_worker()


def test_inline_mode_is_unchanged():
    src = Synthetic(); src.step(); pub = Publication(lease_seconds=3600)
    o = Orchestrator("synthetic", approved_gaps=src.gaps, publication=pub)
    o.consume(src.view())
    v = pub.get()
    assert v["status"] == "ready" and "analysis_stage" not in v["display"]
    assert v["bundle"]["snapshot"]["revision"] == 0 and not o.strategy_busy()


def test_repeated_refresh_requests_cannot_starve_the_full_analysis():
    """A refresh may pre-empt the running strategy once; the strategy run that a
    refresh started is never pre-empted by another refresh."""
    wanted = [False]
    src, pub, o = runtime(aligned=True, partial_requested=lambda: wanted[0])
    o.consume(src.view()); wait_idle(o)
    step_until(src, lambda before, after: after == before)   # preview-only evidence
    wanted[0] = True                                           # refresh pending from here on
    o.consume(src.view())
    assert pub.get()["status"] == CONTEXT_FIRST_STATUS and o.strategy_busy()
    assert not o.refresh_may_preempt()
    # Another refresh with new preview-only evidence while that run is computing.
    step_until(src, lambda before, after: after > before)    # minute closes: a new bar always preempts
    src2_view = src.view()
    wanted[0] = True
    step_count = o.stats["skipped_busy"]
    o.consume(src2_view)                                       # new bar: context-first, strategy restarts
    assert o.stats["context_first"] == 3
    assert not o.refresh_may_preempt()                         # restarted run inherits refresh origin
    step_until(src, lambda before, after: after == before)
    o.consume(src.view())                                      # preview-only + refresh: deferred
    assert o.stats["skipped_busy"] == step_count + 1
    wait_idle(o)
    assert pub.get()["display"]["analysis_stage"] == "full" and pub.get()["status"] == "ready"
    validate_snapshot_sequence(list(o.engine.history))
    o.close_worker()


def captured_runtime(lease_seconds=3600, **kw):
    """Background-mode orchestrator whose jobs are captured, then run synchronously."""
    src = Synthetic(); src.step()
    pub = Publication(lease_seconds=lease_seconds)
    o = Orchestrator("synthetic", approved_gaps=src.gaps, publication=pub, background_strategy=True, **kw)
    jobs = []
    o._submit = jobs.append
    return src, pub, o, jobs


def test_job_queued_before_a_newer_context_first_commit_is_superseded_not_a_failure():
    src, pub, o, jobs = captured_runtime()
    o.consume(src.view())
    step_until(src, lambda before, after: after > before)
    o.consume(src.view())                                   # newer context-first committed
    newest = pub.get()["bundle"]["snapshot"]["snapshot_id"]
    o._run_strategy(jobs[0])                                # stale revision target
    assert o.stats["strategy_superseded"] == 1 and o.stats["strategy_failed"] == 0
    assert not o.was_blocked and pub.get()["status"] == CONTEXT_FIRST_STATUS
    assert pub.get()["bundle"]["snapshot"]["snapshot_id"] == newest
    o._run_strategy(jobs[1])                                # current target still publishes
    assert pub.get()["bundle"]["snapshot"]["supersedes_id"] == newest


def test_result_finishing_after_the_original_lease_is_withheld_never_current():
    """Coordinator finding on PR #48: a late full result must not be published as
    current with a new lease."""
    published = []
    src, pub, o, jobs = captured_runtime(lease_seconds=0.2, on_publish=published.append)
    o.consume(src.view())
    partial = o.engine.last_snapshot()
    before = len(published)
    time.sleep(0.3)
    assert pub.get()["status"] == "publication_expired"
    o._run_strategy(jobs[0])
    assert o.stats["strategy_withheld_expired"] == 1 and o.stats["strategy_published"] == 0
    assert pub.get()["status"] == "publication_expired" and pub.get()["bundle"] is None
    assert len(published) == before                         # refresh.tick never sees it
    assert o.engine.last_snapshot()["snapshot_id"] == partial["snapshot_id"]   # not committed
    assert not o.was_blocked


def test_result_within_the_lease_carries_the_original_deadline_not_a_new_one():
    src, pub, o, jobs = captured_runtime(lease_seconds=120)
    o.consume(src.view())
    partial_id, started = pub.current_lease()
    o._run_strategy(jobs[0])
    current_id, at = pub.current_lease()
    v = pub.get()
    assert v["status"] == "ready" and v["bundle"]["snapshot"]["supersedes_id"] == partial_id
    assert at == started                                     # no renewal
    pub.lease = 0.01 + (time.monotonic() - started)          # expires at the ORIGINAL start
    time.sleep(0.05)
    assert pub.get()["status"] == "publication_expired"


def test_late_result_cannot_complete_a_pending_manual_refresh():
    from src.premarket_refresh_service import PremarketRefresh
    pending = [False]
    src, pub, o, jobs = captured_runtime(lease_seconds=0.2, partial_requested=lambda: pending[0])
    refresh = PremarketRefresh()
    o.on_publish = refresh.tick
    o.consume(src.view())
    time.sleep(0.3)
    r, _ = refresh.request(pub.get())
    o._run_strategy(jobs[0])                                 # late: withheld
    got = refresh.get(r["request_id"], None)
    assert got["status"] != "completed"
    assert o.stats["strategy_withheld_expired"] == 1


def test_warmup_context_is_canonical_and_independent_of_full_strategy():
    from tests.test_contextual_runtime import short_source
    src=short_source(); src.step()
    pub=Publication(lease_seconds=600)
    o=Orchestrator("synthetic", approved_gaps=src.gaps, publication=pub,
                   background_strategy=True)
    jobs=[]; o._submit=jobs.append
    o.consume(src.view())
    v=pub.get(); s=v["bundle"]["snapshot"]; ctx=v["display"]["contextual_levels"]
    assert v["status"]==CONTEXT_FIRST_STATUS and s["feed"]["freshness"]=="fresh"
    assert is_context_first(s) and s["revision"]==0 and not jobs
    assert s["setup_state"]=="NO ANALYSIS" and not s["drawings"]
    assert s["timeframes"]["4h"]["snr"]["availability"]!="available"
    assert s["timeframes"]["1m"]["snr"]["availability"]=="available"
    assert ctx["fresh"] and ctx["snapshot_id"]==s["snapshot_id"]
    assert len([e for e in ctx["entries"] if e["category"]=="levels"])==8
    assert all(e["drawing"]["status"]=="active" and e["drawing"]["scenario_id"] is None
               for e in ctx["entries"])


def test_expired_observation_cannot_be_reissued_by_poll_or_disconnect(monkeypatch):
    from copy import deepcopy
    from datetime import datetime, timedelta
    import src.live_first_runtime as runtime_module
    clock=[100.0]
    monkeypatch.setattr(runtime_module,"monotonic",lambda:clock[0])
    src,pub,o,jobs=captured_runtime(lease_seconds=20)
    view=src.view(); o.consume(view)
    first=pub.get()
    assert first["bundle"] and len(jobs)==1
    clock[0]=121.0
    later=deepcopy(view)
    later["as_of_utc"]=(datetime.fromisoformat(view["as_of_utc"])+timedelta(seconds=1)).isoformat()
    o.consume(later)
    assert pub.get()["bundle"] is None and len(jobs)==1 and pub.at==100.0
    o.block("feed_unhealthy")
    o.consume(later)
    assert pub.get()["bundle"] is None and len(jobs)==1
    src.step(); o.consume(src.view())
    assert pub.get()["bundle"] and len(jobs)==2 and pub.at==121.0


def test_revision_preserves_absolute_issued_and_expiry_fields():
    src,pub,o,jobs=captured_runtime()
    o.consume(src.view()); first=pub.get()
    o._run_strategy(jobs[0]); full=pub.get()
    assert full["bundle"]["snapshot"]["supersedes_id"]==first["bundle"]["snapshot"]["snapshot_id"]
    assert full["publication_issued_utc"]==first["publication_issued_utc"]
    assert full["publication_expires_utc"]==first["publication_expires_utc"]


def test_superseded_strategy_exception_cannot_block_newer_context(monkeypatch):
    src,pub,o,jobs=captured_runtime()
    o.consume(src.view())
    src.step(); o.consume(src.view())
    newest=pub.get()["bundle"]["snapshot"]["snapshot_id"]
    def fail(*args,**kwargs): raise RuntimeError("synthetic worker failure")
    monkeypatch.setattr(o.engine,"prepare",fail)
    o._run_strategy(jobs[0])
    assert pub.get()["bundle"]["snapshot"]["snapshot_id"]==newest
    assert not o.was_blocked


def test_original_lease_expiring_during_full_sidecar_is_withheld(monkeypatch):
    import src.live_first_runtime as runtime_module
    clock=[100.0]
    monkeypatch.setattr(runtime_module,"monotonic",lambda:clock[0])
    published=[]
    src,pub,o,jobs=captured_runtime(lease_seconds=20,on_publish=published.append)
    o.consume(src.view())
    partial=o.engine.last_snapshot()
    before=len(published)
    original=o._envelope
    def slow_sidecar(*args,**kwargs):
        result=original(*args,**kwargs)
        if kwargs.get("stage")=="full": clock[0]=121.0
        return result
    monkeypatch.setattr(o,"_envelope",slow_sidecar)
    o._run_strategy(jobs[0])
    assert pub.get()["bundle"] is None and len(published)==before
    assert o.engine.last_snapshot()["snapshot_id"]==partial["snapshot_id"]
    assert o.stats["strategy_withheld_expired"]==1 and o.stats["strategy_published"]==0


def test_expired_publication_is_not_starved_by_a_doomed_preview_only_strategy_job():
    """B02 D-1: after a full result, a preview-only change submits a direct full job
    on the remaining ORIGINAL lease. If that lease expires while the worker is still
    busy, the next preview-only poll must publish fresh independent context instead
    of being skipped until the doomed job ends. The expired lease is never renewed
    and the doomed result stays withheld."""
    from datetime import UTC, datetime, timedelta
    src = Synthetic(); src.step(); src.step()               # next step is preview-only
    pub = Publication(lease_seconds=3600)
    o = Orchestrator("synthetic", approved_gaps=src.gaps, publication=pub, background_strategy=True)
    jobs = []
    o._submit = jobs.append
    o.consume(src.view())
    o._run_strategy(jobs[0])
    assert pub.get()["status"] == "ready"
    full_id, full_lease = pub.current_lease()
    step_until(src, lambda before, after: after == before)
    o.consume(src.view())                                   # direct full job on the remaining lease
    assert len(jobs) == 2 and jobs[1]["expect_current"] == full_id and jobs[1]["lease_started"] == full_lease
    o._running = jobs[1]                                    # the worker is busy with it
    assert o.strategy_busy()
    pub.expires_utc = datetime.now(UTC) - timedelta(seconds=1)   # its original lease passes
    assert pub.get()["status"] == "publication_expired"
    later = src.view()                                      # a later preview of the same open minute
    later["as_of_utc"] = (datetime.fromisoformat(later["as_of_utc"]) + timedelta(seconds=5)).isoformat()
    later["provisional"] = dict(later["provisional"], received_at_utc=later["as_of_utc"])
    o.consume(later)                                        # newer preview while the worker is busy
    assert o.stats["skipped_busy"] == 0
    v = pub.get()
    assert v["status"] == CONTEXT_FIRST_STATUS and v["bundle"] is not None
    assert v["bundle"]["snapshot"]["snapshot_id"] != full_id
    # the doomed job's late result is withheld/superseded, never current
    o._running = None
    o._run_strategy(jobs[1])
    assert o.stats["strategy_published"] == 1               # only the first full result
    assert pub.get()["status"] == CONTEXT_FIRST_STATUS
    assert pub.get()["bundle"]["snapshot"]["snapshot_id"] != full_id


def test_quiet_minute_boundary_withholds_without_discarding_engine_session_or_lease_rules():
    """B02 D-2: crossing a minute boundary with no new trade/bar withholds the old
    reading (never renewed or re-dated) but must not rebuild the engine: the epoch,
    the engine and the session id survive, and the next real observation publishes
    context under a new lease on the same session."""
    from datetime import datetime, timedelta
    src = Synthetic(); src.step(); src.step()
    pub = Publication(lease_seconds=3600)
    o = Orchestrator("synthetic", approved_gaps=src.gaps, publication=pub, background_strategy=True)
    jobs = []
    o._submit = jobs.append
    view = src.view()
    o.consume(view)
    o._run_strategy(jobs[0])
    first = pub.get()
    assert first["status"] == "ready"
    session, epoch, engine = first["bundle"]["snapshot"]["session_id"], o.epoch, o.engine
    quiet = dict(view, as_of_utc=(datetime.fromisoformat(view["as_of_utc"]) + timedelta(seconds=65)).isoformat())
    o.consume(quiet)                                        # next minute, same evidence
    assert pub.get()["status"] == "awaiting_new_observation" and pub.get()["bundle"] is None
    assert o.epoch == epoch and o.engine is engine
    n = len(jobs)
    o.consume(quiet)                                        # polling again never reissues the old reading
    assert pub.get()["bundle"] is None and len(jobs) == n
    src.step(); src.step()
    o.consume(src.view())                                   # real new evidence
    v = pub.get()
    assert v["bundle"] is not None and v["bundle"]["snapshot"]["session_id"] == session
    assert v["bundle"]["snapshot"]["snapshot_id"] != first["bundle"]["snapshot"]["snapshot_id"]
    assert o.epoch == epoch and o.engine is engine
    validate_snapshot_sequence(list(o.engine.history))


def test_d1_admission_respects_earlier_live_deadlines(monkeypatch):
    """Exercise admission with a live-shaped old envelope, synthetic new evidence.
    No provider access; original server lease is deliberately still valid."""
    from datetime import UTC, datetime, timedelta
    import pytest
    for expired in ("provider", "completed"):
        src = Synthetic(); src.step(); src.step()
        pub = Publication(lease_seconds=3600)
        o = Orchestrator("synthetic", approved_gaps=src.gaps, publication=pub, background_strategy=True)
        jobs = []; o._submit = jobs.append
        o.consume(src.view()); o._run_strategy(jobs[0])
        full_id, lease = pub.current_lease()
        step_until(src, lambda before, after: after == before)
        o.consume(src.view())
        o._running = jobs[1]
        now = datetime.now(UTC)
        with pub.lock:
            pub.value["mode"] = "live"
            pub.value["provider_expires_utc"] = (now + timedelta(seconds=-1 if expired=="provider" else 60)).isoformat()
            snapshot = pub.value["bundle"]["snapshot"]
            snapshot["last_completed_candle"]["close_utc"] = (now - timedelta(seconds=3600 if expired=="completed" else 1)).isoformat()
            snapshot["feed"]["max_completed_age_seconds"] = 120
        assert not pub.lease_expired(lease)
        assert pub.get()["bundle"] is not None
        assert o._current_context()["bundle"] is None
        later = src.view()
        later["as_of_utc"] = (datetime.fromisoformat(later["as_of_utc"]) + timedelta(seconds=5)).isoformat()
        later["provisional"] = dict(later["provisional"], received_at_utc=later["as_of_utc"])
        o.consume(later)
        assert pub.get()["status"] == CONTEXT_FIRST_STATUS
        assert pub.current_lease()[0] != full_id
        o._running = None
        o._run_strategy(jobs[1])
        assert o.stats["strategy_published"] == 1
        assert pub.get()["status"] == CONTEXT_FIRST_STATUS


def test_d2_healthy_withhold_does_not_erase_reentrant_unhealthy_block():
    from datetime import datetime, timedelta
    src = Synthetic(); src.step(); src.step()
    pub = Publication(lease_seconds=3600)
    o = Orchestrator("synthetic", approved_gaps=src.gaps, publication=pub, background_strategy=True)
    jobs = []; o._submit = jobs.append
    view = src.view(); o.consume(view); o._run_strategy(jobs[0])
    epoch = o.epoch
    def callback(value):
        if value["status"] == "awaiting_new_observation":
            o.block("feed_unhealthy")
    o.on_publish = callback
    quiet = dict(view, as_of_utc=(datetime.fromisoformat(view["as_of_utc"]) + timedelta(seconds=65)).isoformat())
    o.consume(quiet)
    assert o.was_blocked and pub.get()["bundle"] is None
    o.consume(quiet)
    assert o.was_blocked and o.epoch == epoch
    src.step(); src.step(); o.consume(src.view())
    assert o.epoch > epoch and pub.get()["bundle"] is not None


def test_d2_worker_block_between_recovery_and_admission_preserves_new_evidence(monkeypatch):
    """Deterministic worker-failure interleaving before admission."""
    src,pub,o,jobs=captured_runtime()
    o.consume(src.view())
    o._run_strategy(jobs[0])
    epoch=o.epoch
    src.step()
    view=src.view()
    original=o.strategy_busy
    # Ensure a preview-only admission path, with a worker block at its check.
    step_until(src, lambda before, after: after == before)
    view=src.view()
    # First consume any completed bars so the next observation is preview-only.
    o.consume(view)
    epoch=o.epoch
    step_until(src, lambda before, after: after == before)
    view=src.view()
    watermark=dict(o.observation_watermarks)
    def worker_block():
        o.block("feed_unhealthy")
        return False
    monkeypatch.setattr(o,"strategy_busy",worker_block)
    o.consume(view)
    assert o.was_blocked and pub.get()["bundle"] is None
    assert o.observation_watermarks == watermark
    monkeypatch.setattr(o,"strategy_busy",original)
    o.consume(view)
    assert o.epoch > epoch and pub.get()["bundle"] is not None
