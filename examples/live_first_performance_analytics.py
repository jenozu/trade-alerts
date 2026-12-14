"""Runnable synthetic-only review output; temporary local storage."""
import json
from tempfile import TemporaryDirectory

from src.performance_analytics import PerformanceAnalytics
from src.session_storage import SessionStorage, now
from src.trading_journal import TradingJournal
from tests.fixtures.live_first.generate import instrument


def main():
    with TemporaryDirectory() as directory, SessionStorage(directory) as storage:
        journal=TradingJournal(storage)
        t=journal.create(category="replay",instrument=instrument(),direction="long",
            planned_at="2026-12-10T14:27:00Z",planned_entry=20000,planned_stop=19980,
            planned_quantity=2,setup="continuation")
        journal.add_fill(t,side="buy",quantity=2,price=20000,executed_at="2026-12-10T14:28:00Z",
                         commission=1,fees=0)
        journal.add_fill(t,side="sell",quantity=2,price=20020,executed_at="2026-12-10T14:29:00Z",
                         commission=1,fees=0)
        journal.add_note(t,text="fabricated practice reflection",observations=["followed_plan"])
        analytics=PerformanceAnalytics(journal)
        result=analytics.report(category="replay",cutoff_utc=now(),group_by="setup")
        assert result["summary"]["gross"]["value"]=="80"
        assert result["summary"]["net"]["value"]=="78"
        print(json.dumps(result,indent=2))


if __name__=="__main__":
    main()
