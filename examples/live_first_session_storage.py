"""Run from repository root: python -m examples.live_first_session_storage."""
import json
from pathlib import Path

from src.session_storage import SessionStorage

def main():
    s = json.loads(Path("tests/fixtures/live_first/ready.json").read_text(encoding="utf-8"))
    with SessionStorage(Path("data/session-recordings") / "synthetic-demo") as store:
        store.publish({"snapshot":s,"candles":{"1m":[s["last_completed_candle"]]}})
        print(store.verify(s["session_id"]))
        print(store.recovery_state(s["session_id"]))
        print(store.export_candles_parquet(s["session_id"],s["analysis_at_utc"]))

if __name__ == "__main__":
    main()
