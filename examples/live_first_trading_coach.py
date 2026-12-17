"""Synthetic local demonstration; no real data or external service."""
from tempfile import TemporaryDirectory
from datetime import datetime, timezone
import json
from src.session_storage import SessionStorage
from src.trading_journal import TradingJournal
from src.trading_coach import TradingCoach
from tests.test_trading_journal import create, add

def main():
    with TemporaryDirectory() as folder:
        with SessionStorage(folder) as store:
            journal=TradingJournal(store)
            coach=TradingCoach(journal)
            tid=create(journal,category="replay")
            add(journal,tid,"buy",1,20000,commission=0,fees=0)
            add(journal,tid,"sell",1,19995,60,commission=0,fees=0)
            cutoff=datetime.now(timezone.utc).isoformat()
            print(json.dumps(coach.practice_review(tid,cutoff_utc=cutoff),indent=2))

if __name__=="__main__":
    main()
