from datetime import datetime, timedelta, timezone

from src.premarket_refresh_service import PremarketRefresh


class Clock:
    def __init__(self, t): self.t = t
    def __call__(self): return self.t


def pub(sid, status="ready", gate="ready"):
    snap = dict(snapshot_id=sid, as_of_utc="2026-12-17T14:24:00+00:00", analysis_at_utc="2026-12-17T14:24:01+00:00",
                instrument=dict(symbol="MNQ", contract_id="SYNTH:MNQ", contract_name="MNQH27"))
    return dict(mode="synthetic", status=status, bundle=dict(snapshot=snap),
                display=dict(analysis_gate=dict(state=gate, not_ready=[] if gate == "ready" else ["4h"])))


def test_request_completes_only_on_new_snapshot_and_marks_older_historical():
    clock = Clock(datetime(2026, 12, 17, 14, 0, tzinfo=timezone.utc))
    svc = PremarketRefresh(clock=clock, schedule_et=())
    first = svc.request(pub("a"))
    svc.tick(pub("a"))
    assert svc.get(first["request_id"])["status"] == "pending"
    clock.t += timedelta(seconds=2)
    svc.tick(pub("b"))
    done = svc.get(first["request_id"])
    assert done["status"] == "completed" and done["latency_ms"] == 2000 and done["historical"] is False
    assert done["result"]["snapshot_id"] == "b" and done["result"]["contract"]["contract_name"] == "MNQH27"
    assert done["result"]["analysis_cutoff_utc"] == "2026-12-17T14:24:00+00:00" and done["result"]["actionable"]
    second = svc.request(pub("b"))
    svc.tick(pub("c", status="warming_up_or_degraded", gate="warming_up"))
    assert svc.get(first["request_id"])["historical"] is True
    latest = svc.summary()["current"]
    assert latest["request_id"] == second["request_id"] and latest["result"]["actionable"] is False
    assert latest["result"]["readiness"] == {"state": "warming_up", "not_ready": ["4h"]}


def test_stale_or_unavailable_publication_times_out_instead_of_promoting():
    clock = Clock(datetime(2026, 12, 17, 14, 0, tzinfo=timezone.utc))
    svc = PremarketRefresh(clock=clock, timeout_seconds=5, schedule_et=())
    r = svc.request(pub("a"))
    clock.t += timedelta(seconds=5)
    svc.tick(dict(status="completed_bar_expired", bundle=None))
    out = svc.get(r["request_id"])
    assert out["status"] == "failed" and out["result"] is None
    assert out["failure"] == "no_new_validated_analysis:completed_bar_expired"
    svc.tick(pub("b"))
    assert svc.get(r["request_id"])["status"] == "failed" and svc.summary()["current"] is None


def test_scheduled_0925_and_0928_fire_once_per_day():
    clock = Clock(datetime(2026, 12, 17, 14, 24, 59, tzinfo=timezone.utc))  # 09:24:59 ET
    svc = PremarketRefresh(clock=clock)
    svc.tick(pub("a")); assert svc.summary()["requests"] == []
    clock.t += timedelta(seconds=1); svc.tick(pub("a")); svc.tick(pub("a"))
    clock.t += timedelta(minutes=3); svc.tick(pub("a"))
    clock.t += timedelta(minutes=10); svc.tick(pub("a"))
    assert sorted(r["trigger"] for r in svc.summary()["requests"]) == ["scheduled_0925", "scheduled_0928"]


def test_app_endpoints_synthetic():
    from fastapi.testclient import TestClient
    from src import live_first_app
    import time
    with TestClient(live_first_app.create_app("synthetic", interval=0.05, refresh_timeout=180)) as c:
        assert c.post("/api/premarket/refresh", data="x", headers={"content-type": "text/plain"}).status_code == 415
        r = c.post("/api/premarket/refresh", json={})
        assert r.status_code == 202
        rid = r.json()["request_id"]
        for _ in range(3600):
            body = c.get(f"/api/premarket/refresh/{rid}").json()
            if body["status"] != "pending": break
            time.sleep(0.05)
        assert body["status"] == "completed", body
        assert body["result"]["contract"]["symbol"] == "MNQ" and body["completed_utc"] >= body["requested_utc"]
        assert c.get("/api/premarket").json()["current"]["request_id"] == rid
        assert c.get("/api/premarket/refresh/nope").status_code == 404


def test_timeout_applies_on_read_without_worker_tick():
    clock = Clock(datetime(2026, 12, 17, 14, 0, tzinfo=timezone.utc))
    svc = PremarketRefresh(clock=clock, timeout_seconds=5, schedule_et=())
    r = svc.request(pub("a"))
    clock.t += timedelta(seconds=6)
    out = svc.get(r["request_id"])
    assert out["status"] == "failed" and out["failure"] == "no_new_validated_analysis:timeout"
