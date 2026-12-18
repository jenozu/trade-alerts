"""Test the actual FastAPI B01 HTTP routes with immutable validated B03 envelopes.

The B01 service/runtime path is separately exercised by test_b03_scenario_report_wiring.
No provider, listener activation, chart mutation, or current-state report synthesis.
"""
from copy import deepcopy
from pathlib import Path
import runpy

from fastapi.testclient import TestClient
from src import live_first_app


def test_read_only_http_summary_and_historical_id_retain_their_own_frozen_sources(monkeypatch):
    fixtures = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                                  "dashboard/b03-preview/generate_cases.py"))["cases"]()
    full, historical = fixtures["full"], fixtures["historical"]
    assert full["request_id"] != historical["request_id"]

    class FrozenService:
        def __init__(self, **_kw): pass
        def summary(self, _publication):
            return deepcopy(dict(schema_version="1.2.0", scheduled=False,
                                 latest=full, requests=[full, historical]))
        def get(self, request_id, _publication):
            return deepcopy({full["request_id"]: full, historical["request_id"]: historical}.get(request_id))
        def request(self, _publication, *, trigger="manual"):
            return dict(status="pending", request_id="synthetic-pending",
                        trigger=trigger, actionable=False), True
        def tick(self, _publication): pass
        def has_pending(self): return False

    monkeypatch.setattr(live_first_app, "PremarketRefresh", FrozenService)
    client = TestClient(live_first_app.create_app("synthetic"))
    summary = client.get("/api/premarket")
    assert summary.status_code == 200 and summary.headers["cache-control"] == "no-store"
    data = summary.json()
    assert data["latest"]["request_id"] == full["request_id"]
    assert data["latest"]["scenario_report"]["status"] == "completed_as_of"
    assert data["latest"]["scenario_report"]["informational"] is True
    assert data["latest"]["scenario_report"]["actionable"] is False
    old = client.get("/api/premarket/refresh/" + historical["request_id"])
    assert old.status_code == 200 and old.headers["cache-control"] == "no-store"
    old_record = old.json()
    assert old_record["historical"] is True
    assert old_record["scenario_report"]["historical"] is True
    # Full and historical synthetic cases intentionally use the same snapshot.
    # Their immutable request identities and report scopes differ, not market ticks.
    assert old_record["scenario_report"]["source_ref"] == historical["scenario_report"]["source_ref"]
    assert old_record["request_id"] != full["request_id"]
    assert old_record["result"]["report_scope"] == "partial_independent_context"
    assert "current" not in old_record["scenario_report"]
    assert client.get("/api/premarket/refresh/unknown").status_code == 404
    assert client.post("/api/premarket/refresh", data="").status_code == 415
    response = client.post("/api/premarket/refresh", json={})
    assert response.status_code == 202 and response.json()["actionable"] is False
    # Independent /api/state access never rewrites or renews any historical envelope.
    client.get("/api/state")
    assert client.get("/api/premarket/refresh/" + historical["request_id"]).json() == old_record
