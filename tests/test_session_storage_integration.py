"""Optional compatibility test on the pinned #28 checkout; synthetic only."""
import pytest

runtime_module = pytest.importorskip("src.live_first_runtime")
sources_module = pytest.importorskip("src.live_first_sources")

from src.session_storage import SessionStorage

def test_orchestrator_recorder_protocol(tmp_path):
    source = sources_module.Synthetic()
    with SessionStorage(tmp_path) as storage:
        runtime = runtime_module.Orchestrator(approved_gaps=source.gaps,recorder=storage,
                                              publication=runtime_module.Publication(lease_seconds=600))
        try:
            first = None
            for _ in range(2):
                source.step()
                runtime.consume(source.view())
                state = runtime.publication.get()
                assert state.get("bundle"),(state,runtime.last_error)
                bundle = state["bundle"]
                s = bundle["snapshot"]
                sid = s["session_id"]
                assert storage.bundle_at(sid,s["analysis_at_utc"])==bundle
                assert storage.verify(sid)["snapshots"]>=1
                if first is None:
                    first=s
                else:
                    assert storage.latest_snapshot_at(first["session_id"],first["analysis_at_utc"])==first
            assert storage.trades_at(sid,s["analysis_at_utc"],practice=False)==[]
        finally:
            runtime.close()
            source.close()
