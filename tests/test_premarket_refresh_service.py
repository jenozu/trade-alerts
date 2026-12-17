import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.premarket_refresh_service import PremarketRefresh

BASE = json.loads((Path(__file__).parent / "fixtures/live_first/ready.json").read_text(encoding="utf-8"))
BASE["provenance"]["analysis_origin"] = "engine_recorded"
T0 = datetime(2026, 12, 10, 14, 28, 1, tzinfo=timezone.utc)  # fixture cutoff 14:28:00


class Clock:
    def __init__(self, t): self.t = t
    def __call__(self): return self.t
    def advance(self, seconds): self.t += timedelta(seconds=seconds)


def _swap_instrument(node, old, new):
    if isinstance(node, dict):
        if node == old:
            node.clear(); node.update(copy.deepcopy(new)); return
        for v in node.values(): _swap_instrument(v, old, new)
    elif isinstance(node, list):
        for v in node: _swap_instrument(v, old, new)


def snap(seq, analysis_at, *, session="synthetic:example", feed=None, contract=None):
    s = copy.deepcopy(BASE)
    s.update(snapshot_id=f"{session}:{seq}", session_id=session, sequence=seq,
             analysis_at_utc=analysis_at.isoformat())
    if feed:
        s["feed"].update(feed)
        # A non-fresh feed is canonically valid only without actionable content.
        s.update(preferred_scenario=None, alternative_scenario=None, setup_state="NO ANALYSIS", drawings=[])
    if contract:
        new = dict(s["instrument"], contract_id=contract, rollover_id=contract)
        _swap_instrument(s, copy.deepcopy(s["instrument"]), new)
    return s


def pub(snapshot, status="ready", gate="ready"):
    return dict(mode="synthetic", status=status, bundle=dict(snapshot=snapshot),
                display=dict(analysis_gate=dict(state=gate, not_ready=[] if gate == "ready" else ["4h"])))


EXPIRED = dict(mode="synthetic", status="publication_expired", bundle=None)


def setup(timeout=30):
    clock = Clock(T0)
    return clock, PremarketRefresh(clock=clock, timeout_seconds=timeout)


def test_completes_only_from_causal_same_stream_snapshot():
    clock, svc = setup()
    before = pub(snap(2, T0 - timedelta(seconds=1)))
    r, created = svc.request(before)
    assert created
    svc.tick(before)                                   # same snapshot, analysed before the request
    assert svc.get(r["request_id"], before)["last_rejection"] == "analysis_precedes_request"
    stale = pub(snap(3, T0 - timedelta(milliseconds=1)))
    svc.tick(stale)                                    # analysed before the request
    assert svc.get(r["request_id"], stale)["last_rejection"] == "analysis_precedes_request"
    clock.advance(2)
    fresh = pub(snap(4, T0 + timedelta(seconds=1)))
    svc.tick(fresh)
    out = svc.get(r["request_id"], fresh)
    assert out["status"] == "completed" and out["latency_ms"] == 2000
    assert out["current"] and out["actionable"] and not out["historical"]
    assert out["result"]["analysis_cutoff_utc"] == "2026-12-10T14:28:00+00:00"
    assert out["result"]["contract"]["contract_name"] == "MNQZ26" and out["result"]["sequence"] == 4


def test_rejects_invalid_or_non_engine_snapshot():
    clock, svc = setup()
    r, _ = svc.request(EXPIRED)
    manual = snap(2, T0 + timedelta(seconds=1)); manual["provenance"]["analysis_origin"] = "manual_example"
    svc.tick(pub(manual))
    assert svc.get(r["request_id"], EXPIRED)["last_rejection"] == "snapshot_invalid"


def test_rejects_disconnected_feed_and_non_current_publication():
    clock, svc = setup()
    r, _ = svc.request(EXPIRED)
    down = snap(2, T0 + timedelta(seconds=1), feed=dict(connection="disconnected", freshness="stale"))
    svc.tick(pub(down))
    assert svc.get(r["request_id"], EXPIRED)["last_rejection"] == "feed_not_fresh"
    gated = PremarketRefresh(clock=clock, is_current=lambda v: False)
    g, _ = gated.request(EXPIRED)
    gated.tick(pub(snap(3, T0 + timedelta(seconds=1))))
    assert gated.get(g["request_id"], EXPIRED)["last_rejection"] == "publication_not_current"


def test_rejects_rollover_or_session_change_relative_to_request_baseline():
    clock, svc = setup()
    base = pub(snap(2, T0 - timedelta(seconds=1)))
    r, _ = svc.request(base)
    svc.tick(pub(snap(3, T0 + timedelta(seconds=1), contract="SYNTH:MNQ:2027-03")))
    assert svc.get(r["request_id"], base)["last_rejection"] == "session_or_contract_changed"
    svc.tick(pub(snap(4, T0 + timedelta(seconds=1), session="synthetic:other")))
    assert svc.get(r["request_id"], base)["last_rejection"] == "session_or_contract_changed"


def test_timeout_enforced_in_tick_before_acceptance():
    clock, svc = setup(timeout=5)
    r, _ = svc.request(EXPIRED)
    clock.advance(5)
    late = pub(snap(2, T0 + timedelta(seconds=4)))   # valid, but seen after the deadline
    svc.tick(late)                                     # no status read in between
    out = svc.get(r["request_id"], late)
    assert out["status"] == "failed" and out["failure"] == "timeout:no_publication" and out["result"] is None


def test_timeout_applies_on_read_without_tick():
    clock, svc = setup(timeout=5)
    r, _ = svc.request(EXPIRED)
    clock.advance(6)
    assert svc.get(r["request_id"], EXPIRED)["status"] == "failed"


def test_duplicate_request_reuses_pending():
    clock, svc = setup()
    a, created_a = svc.request(EXPIRED)
    b, created_b = svc.request(EXPIRED)
    assert created_a and not created_b and a["request_id"] == b["request_id"]
    assert len(svc.summary(EXPIRED)["requests"]) == 1


def test_superseded_report_is_historical_and_never_actionable():
    clock, svc = setup()
    first, _ = svc.request(EXPIRED)
    p1 = pub(snap(2, T0 + timedelta(seconds=1)))
    svc.tick(p1)
    second, _ = svc.request(p1)
    p2 = pub(snap(3, T0 + timedelta(seconds=2)))
    svc.tick(p2)
    old = svc.get(first["request_id"], p2)
    assert old["historical"] and not old["current"] and not old["actionable"]
    assert old["not_current_reason"] == "superseded"
    assert svc.summary(p2)["latest"]["request_id"] == second["request_id"]


def test_current_and_actionable_lost_on_expiry_disconnect_session_and_rollover():
    clock, svc = setup()
    r, _ = svc.request(EXPIRED)
    svc.tick(pub(snap(2, T0 + timedelta(seconds=1))))
    rid = r["request_id"]
    later = lambda **kw: pub(snap(5, T0 + timedelta(seconds=9), **kw))
    assert svc.get(rid, later())["actionable"]
    cases = {
        "publication_unavailable:publication_expired": EXPIRED,
        "feed_not_fresh": later(feed=dict(connection="disconnected", freshness="stale")),
        "session_changed": later(session="synthetic:next"),
        "contract_changed": later(contract="SYNTH:MNQ:2027-03"),
    }
    for reason, value in cases.items():
        out = svc.get(rid, value)
        assert (out["current"], out["actionable"], out["not_current_reason"]) == (False, False, reason)
    warming = pub(snap(5, T0 + timedelta(seconds=9)), status="warming_up_or_degraded", gate="warming_up")
    out = svc.get(rid, warming)
    assert out["current"] and not out["actionable"]
    assert svc.get(rid, later())["actionable"]          # recomputed, never stored


def test_not_ready_at_completion_is_never_actionable():
    clock, svc = setup()
    r, _ = svc.request(EXPIRED)
    svc.tick(pub(snap(2, T0 + timedelta(seconds=1)), status="warming_up_or_degraded", gate="warming_up"))
    out = svc.get(r["request_id"], pub(snap(3, T0 + timedelta(seconds=2))))
    assert out["status"] == "completed" and out["current"] and not out["actionable"]
    assert out["result"]["readiness"] == {"state": "warming_up", "not_ready": ["4h"]}


def test_no_automatic_schedule():
    clock = Clock(datetime(2026, 12, 17, 14, 25, 30, tzinfo=timezone.utc))  # 09:25:30 ET
    svc = PremarketRefresh(clock=clock)
    svc.tick(pub(snap(2, clock.t)))
    assert svc.summary(EXPIRED)["requests"] == [] and svc.summary(EXPIRED)["scheduled"] is False


def test_app_endpoints_synthetic():
    from fastapi.testclient import TestClient
    from src import live_first_app
    import time
    with TestClient(live_first_app.create_app("synthetic", interval=0.05, refresh_timeout=180)) as c:
        assert c.post("/api/premarket/refresh", content="x", headers={"content-type": "text/plain"}).status_code == 415
        r = c.post("/api/premarket/refresh", json={})
        assert r.status_code == 202
        dup = c.post("/api/premarket/refresh", json={})
        assert dup.status_code == 200 and dup.json()["request_id"] == r.json()["request_id"]
        rid = r.json()["request_id"]
        for _ in range(3600):
            body = c.get(f"/api/premarket/refresh/{rid}").json()
            if body["status"] != "pending": break
            time.sleep(0.05)
        assert body["status"] == "completed", (body["failure"], body["last_rejection"])
        assert body["result"]["contract"]["symbol"] == "MNQ"
        assert body["result"]["analysis_at_utc"] >= body["requested_utc"]
        assert c.get("/api/premarket").json()["latest"]["request_id"] == rid
        assert c.get("/api/premarket/refresh/nope").status_code == 404
