"""Runnable synthetic replay demonstration; temporary private SQLite only."""
from copy import deepcopy
from datetime import datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from src.blind_practice import BlindPractice
from src.session_storage import SessionStorage
from tests.fixtures.live_first.generate import candle, instrument

T = "2026-12-10T14:28:00+00:00"


def at(seconds):
    return (datetime.fromisoformat(T)+timedelta(seconds=seconds)).isoformat()


def bar(offset, o, h, l, c, *, tf="1m", completed=True, published=None, volume=100):
    start = datetime.fromisoformat(at(offset))
    receipt = datetime.fromisoformat(at(published)) if published is not None else None
    v = candle(start, int(o*4), int(c*4), tf=tf, completed=completed,
               received=receipt, volume=volume)
    v.update(high=h,low=l)
    return v


def populate(store, *, interruption=False, missing=False, late=False):
    s = json.loads(Path("tests/fixtures/live_first/ready.json").read_text(encoding="utf-8"))
    sid = s["session_id"]
    store.publish({"snapshot":s,"candles":{"1m":[s["last_completed_candle"]]}})
    revised = deepcopy(s)
    revised.update(snapshot_id=s["snapshot_id"]+":replay-revision",
                   supersedes_id=s["snapshot_id"],revision=s["revision"]+1,
                   sequence=s["sequence"]+1,analysis_at_utc=at(5))
    revised["warnings"].append("synthetic revision")
    store.append_snapshot(revised)
    p = bar(0,20004,20005,20003,20004,completed=False,published=15)
    store.append_candle(sid,p,available_at_utc=at(15))
    b = bar(0,20004,20006,20003,20005,published=61 if late else 60)
    store.append_candle(sid,b,available_at_utc=at(61 if late else 60))
    if interruption:
        store.record_gap(sid,start_utc=at(65),detected_utc=at(70),reason="synthetic interruption")
    if not missing:
        store.append_candle(sid,bar(60,20005,20008,20004,20007),available_at_utc=at(120))
    # A higher-timeframe candle is only visible at its actual publication.
    h = bar(-180,20000,20008,19999,20007,tf="5m")
    store.append_candle(sid,h,available_at_utc=at(120))
    store.append_candle(sid,bar(120,20007,20015,20005,20012),available_at_utc=at(180))
    store.append_candle(sid,bar(180,20012,20025,19988,20000),available_at_utc=at(240))
    store.end_session(sid,at(241))
    return sid


def main():
    with TemporaryDirectory() as directory:
        with SessionStorage(directory) as store:
            sid = populate(store)
            p = BlindPractice(store,sid,start=T,slippage_ticks=1,max_fill_per_bar=2,
                              commission_per_contract="0.25",fee_per_contract="0.10")
            p.create_trade(direction="long",entry=20004,stop=19990,size=3,
                           targets=[(20010,1),(20020,2)],reasoning="Synthetic independent plan")
            p.submit(size=3,reasoning="Practice market entry")
            p.step_candle()
            p.step_candle()
            p.step_candle()
            print(json.dumps(p.view()["practice"]["trade"]["metrics"],indent=2))
            p.step_candle()
            print(json.dumps(p.view()["practice"]["ambiguities"],indent=2))
            attempt = p.attempt_id
        with SessionStorage(directory) as store:
            p = BlindPractice(store,attempt_id=attempt)
            assert p.view()["practice"]["blocked"]
            print("Recovered immutable practice attempt:",attempt)


if __name__ == "__main__":
    main()
