"""Controlled synthetic runtime for B01 browser verification (not a pytest module).

Runs the real ``create_app`` routes and B01 refresh service, but replaces the
synthetic market source and engine with a fixture publisher: every cycle it
publishes the canonical ``ready.json`` snapshot (synthetic engine origin) with a
new sequence and the wall-clock analysis time. No production code, deadline or
lease is changed. Usage:

    $env:PYTHONPATH="$PWD;$PWD\\src"; python tests/b01_fixture_runtime.py --port 8792
"""
import argparse
import copy
import json
from datetime import datetime, timezone
from pathlib import Path

import uvicorn

from src import live_first_app

FIXTURE = json.loads((Path(__file__).parent / "fixtures/live_first/ready.json").read_text(encoding="utf-8"))
FIXTURE["provenance"]["analysis_origin"] = "engine_reconstructed"  # synthetic-mode engine origin


class FixtureSource:
    gaps = ()
    def step(self): pass
    def view(self): return {}
    def close(self): pass


class FixtureOrchestrator:
    def __init__(self, mode, *, approved_gaps=(), publication=None, recorder=None, **_b02):
        # B02 runtime options (background strategy, refresh hooks) do not apply
        # to this fixture publisher, which is synchronous by construction.
        self.mode, self.publication, self.recorder, self.sequence = mode, publication, None, 1

    def strategy_busy(self): return False

    def close_worker(self): pass

    def consume(self, view):
        self.sequence += 1
        s = copy.deepcopy(FIXTURE)
        s.update(snapshot_id=f"{s['session_id']}:{self.sequence}", sequence=self.sequence,
                 analysis_at_utc=datetime.now(timezone.utc).isoformat())
        self.publication.set(dict(mode=self.mode, status="ready", bundle=dict(snapshot=s),
                                  display=dict(analysis_gate=dict(state="ready", not_ready=[]))))


def main():
    p = argparse.ArgumentParser(); p.add_argument("--port", type=int, default=8792); a = p.parse_args()
    live_first_app.Synthetic = FixtureSource
    live_first_app.Orchestrator = FixtureOrchestrator
    uvicorn.run(live_first_app.create_app("synthetic", interval=2), host="127.0.0.1", port=a.port, access_log=False)


if __name__ == "__main__":
    main()
