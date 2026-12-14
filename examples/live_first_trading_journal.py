"""Synthetic dashboard integration example; temporary local DB only."""
import json
from tempfile import TemporaryDirectory
from pathlib import Path

from src.trading_journal import TradingJournal
from src.session_storage import SessionStorage
from src.journal_csv import preview_csv, import_csv


def main():
    fixture=Path(__file__).resolve().parents[1]/"tests/fixtures/live_first/ready.json"
    snapshot=json.loads(fixture.read_text(encoding="utf-8"))
    with TemporaryDirectory() as directory, SessionStorage(directory) as storage:
        storage.append_snapshot(snapshot)
        journal=TradingJournal(storage)
        t=journal.create(category="replay",instrument=snapshot["instrument"],direction="long",
                         planned_at=snapshot["analysis_at_utc"],planned_entry=20000,
                         planned_stop=19980,planned_quantity=2,planned_targets=[20030],
                         setup="sweep_retest",reasoning="Synthetic illustration only")
        csv=b"side,time,price,qty,contract,id,commission,fees\nbuy,2026-12-10T14:28:01Z,20000,2,MNQZ26,a,1,0\nsell,2026-12-10T14:29:01Z,20030,2,MNQZ26,b,1,0\n"
        options=dict(mapping={"side":"side","timestamp":"time","price":"price","quantity":"qty",
                             "contract":"contract","execution_id":"id","commission":"commission","fees":"fees"},
                     source="generic-example",scope="synthetic")
        assert not preview_csv(journal,t,csv,**options)["errors"]
        assert not import_csv(journal,t,csv,**options)["errors"]
        f=journal.get(t)["fills"][0]["fill_id"]
        journal.associate(t,decision_id=f,decision_at=snapshot["analysis_at_utc"],
                          session_id=snapshot["session_id"],snapshot_id=snapshot["snapshot_id"])
        journal.add_note(t,text="Synthetic example",observations=["followed_plan"])
        print(json.dumps(journal.get(t),indent=2))


if __name__=="__main__":
    main()
