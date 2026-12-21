"""A07 combined runtime: interactions introduced by merging PR39 (seeded SNR)
into PR40 (contextual runtime). Mocked/synthetic data only; no network.

Conflict resolution under test (src/live_first_runtime.py):
- a retained snapshot never renews the publication lease or provider deadline,
  with or without a seed (PR40 rule wins over PR39's deadline renewal);
- a seeded live reading is recomputed once the wall-clock minute advances
  (PR39 rule, applied as an extra condition);
- seed diagnostics and contextual levels are published side by side, outside
  the recorded bundle, and contextual levels never see seed candles.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

import src.live_first_runtime as runtime_module
from src.live_contracts import TIMEFRAMES, validate_snapshot
from src.live_first_runtime import Orchestrator, Publication
from tests.test_snr_remediation import SeededMock, MOCK_START

UTC = timezone.utc


def seeded(mode="mock"):
    src = SeededMock()
    for _ in range(3):
        src.step()
    runtime = Orchestrator(mode, approved_gaps=src.gaps, publication=Publication(lease_seconds=600))
    return src, runtime


def published(runtime):
    value = runtime.publication.get()
    assert value.get("bundle"), (value, runtime.last_error)
    return value


def test_seed_quality_and_contextual_levels_are_published_together_outside_bundle():
    src, runtime = seeded()
    runtime.consume(src.view())
    pub = published(runtime)
    b, d = pub["bundle"], pub["display"]
    assert pub["status"] == "ready"
    assert validate_snapshot(b["snapshot"]) == b["snapshot"]
    assert d["snr_seed_quality"]["status"] == "seeded"
    ctx = d["contextual_levels"]
    assert ctx["fresh"] and ctx["snapshot_id"] == b["snapshot"]["snapshot_id"]
    assert "snr_seed_quality" not in b and "contextual_levels" not in b and "display" not in b
    # Seed is SNR-only: published candles and contextual market feed are observed data.
    assert all(datetime.fromisoformat(c["open_utc"]) >= MOCK_START
               for bars in b["candles"].values() for c in bars)
    assert ctx["market_feed"]["last_received_utc"] is not None
    for tf in TIMEFRAMES:
        assert d["warmup"][tf]["completed_bars"] >= len(b["candles"][tf])
    runtime.close()


def test_retained_seeded_snapshot_does_not_renew_publication_lease():
    src, runtime = seeded()
    view = src.view()
    view["provisional"] = None
    runtime.consume(view)
    original = published(runtime)
    lease_at = runtime.publication.at
    runtime.consume(advance(view, 1))
    assert runtime.publication.at == lease_at
    assert runtime.publication.get() == original
    runtime.close()


class Clock:
    value = None


class FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return Clock.value if tz is None else Clock.value.astimezone(tz)


@pytest.fixture
def frozen(monkeypatch):
    monkeypatch.setattr(runtime_module, "datetime", FrozenDatetime)
    yield Clock


def advance(view, seconds, at=None):
    """Same rows and preview, observed later: ages advance consistently."""
    v = deepcopy(view)
    v["as_of_utc"] = (at or datetime.fromisoformat(view["as_of_utc"]) + timedelta(seconds=seconds)).isoformat()
    for k in ("age_seconds", "completed_age_seconds"):
        v["feed"][k] = view["feed"][k] + seconds
    return v


def live_view(view, deadline):
    v = deepcopy(view)
    v["provider_expires_utc"] = deadline.isoformat()
    return v


def test_live_seeded_retained_snapshot_never_extends_provider_deadline(frozen):
    src, runtime = seeded("live")
    view = src.view()
    view["provisional"] = None
    cutoff = datetime.fromisoformat(view["as_of_utc"])
    frozen.value = cutoff
    first_deadline = cutoff + timedelta(seconds=20)
    runtime.consume(live_view(view, first_deadline))
    original = published(runtime)
    assert original["provider_expires_utc"] == first_deadline.isoformat()
    lease_at = runtime.publication.at
    # Same minute, same rows, provider offers a later deadline: retained, not renewed.
    frozen.value = cutoff + timedelta(seconds=1)
    later = live_view(advance(view, 1), cutoff + timedelta(seconds=40))
    runtime.consume(later)
    now = runtime.publication.get()
    assert runtime.publication.at == lease_at
    assert now["provider_expires_utc"] == first_deadline.isoformat()
    assert now == original
    runtime.close()


def test_live_seeded_reading_is_recomputed_after_wall_clock_minute_advances(frozen):
    src, runtime = seeded("live")
    view = src.view()
    view["provisional"] = None
    cutoff = datetime.fromisoformat(view["as_of_utc"])
    frozen.value = cutoff
    # The original deadline is still valid after the minute boundary, so only
    # the seeded minute rule (not deadline expiry) can force the recompute.
    runtime.consume(live_view(view, cutoff + timedelta(seconds=180)))
    published(runtime)
    lease_at = runtime.publication.at
    # Provider cutoff stays in the same minute, but wall clock crosses a minute
    # boundary: PR39 requires a recompute rather than retaining a seeded reading.
    frozen.value = cutoff.replace(second=0, microsecond=0) + timedelta(minutes=1, seconds=1)
    later = live_view(advance(view, 1), cutoff + timedelta(seconds=180))
    runtime.consume(later)
    after = runtime.publication.get()
    # Either a fresh validated publication or a fail-closed block; never the old lease.
    assert runtime.publication.at != lease_at
    if after.get("bundle"):
        assert after["provider_expires_utc"] == later["provider_expires_utc"]
    runtime.close()


def test_expired_provider_deadline_blocks_seeded_live_publication(frozen):
    src, runtime = seeded("live")
    view = src.view()
    cutoff = datetime.fromisoformat(view["as_of_utc"])
    frozen.value = cutoff + timedelta(seconds=30)
    runtime.consume(live_view(view, cutoff + timedelta(seconds=20)))
    assert runtime.publication.get().get("bundle") is None
    runtime.close()


def test_seeded_analysis_routes_through_runtime_snr_with_the_view_seed():
    src, runtime = seeded()
    view = src.view()
    calls = []
    original = runtime_module.runtime_snr
    runtime_module.runtime_snr = lambda *a, **k: calls.append(a) or original(*a, **k)
    try:
        runtime.consume(view)
        assert calls, "seeded analysis must use runtime_snr"
        assert calls[-1][3] is view["snr_seed"]
    finally:
        runtime_module.runtime_snr = original
    runtime.close()


def test_live_same_observation_after_expiry_cannot_mint_new_lease(frozen,monkeypatch):
    src,runtime=seeded("live")
    view=src.view(); view["provisional"]=None
    cutoff=datetime.fromisoformat(view["as_of_utc"])
    frozen.value=cutoff
    clock=[100.0]
    monkeypatch.setattr(runtime_module,"monotonic",lambda:clock[0])
    runtime.publication.lease=20
    runtime.consume(live_view(view,cutoff+timedelta(seconds=180)))
    original=published(runtime)
    assert original["publication_expires_utc"]==(cutoff+timedelta(seconds=20)).isoformat()
    clock[0]=121.0; frozen.value=cutoff+timedelta(seconds=1)
    runtime.consume(live_view(advance(view,1),cutoff+timedelta(seconds=240)))
    assert runtime.publication.get()["bundle"] is None and runtime.publication.at==100.0
    runtime.close()
