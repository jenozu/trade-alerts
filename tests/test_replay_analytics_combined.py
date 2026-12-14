"""Synthetic cross-component acceptance, disposable PR #32 validation only."""
from decimal import Decimal
from datetime import datetime, timedelta, timezone

import pytest

from examples.live_first_market_replay import T, at, populate
from src.blind_practice import BlindPractice
from src.performance_analytics import PerformanceAnalytics
from src.session_storage import SessionStorage, stamp
from src.trading_journal import TradingJournal, JournalError
from tests.test_trading_journal import create, add

# Independent wall-clock journal publication, after the synthetic market day.
def knowledge(n):
    return (datetime(2026,12,11,tzinfo=timezone.utc)+timedelta(seconds=n)).isoformat()

def report(a, category, cutoff):
    return a.report(category=category, cutoff_utc=cutoff)

def value(report, key):
    v = report["summary"][key]["value"]
    return None if v is None else Decimal(v)

def test_category_isolation_and_ambiguous_partial_replay(tmp_path, monkeypatch):
    clock = [stamp(knowledge(0))]
    monkeypatch.setattr("src.trading_journal.now", lambda: clock[0])
    with SessionStorage(tmp_path) as store:
        sid = populate(store)
        p = BlindPractice(store,sid,start=T,max_fill_per_bar=2,slippage_ticks=1,
                          commission_per_contract=".25",fee_per_contract=".10")
        j = p.journal
        a = PerformanceAnalytics(j)
        actual = create(j, category="actual")
        add(j,actual,"buy",1,20000,commission=0,fees=0)
        add(j,actual,"sell",1,20010,30,commission=0,fees=0)
        hypothetical = create(j,category="hypothetical")
        with pytest.raises(JournalError):
            add(j,hypothetical,"buy",1,20000)
        # Any legacy ledger read would risk double counting; disallow it.
        monkeypatch.setattr(store,"trades_at",lambda *a,**k: pytest.fail("legacy execution read"))
        p.create_trade(direction="long",entry=20004,stop=19990,size=3,
                       targets=[(20010,1),(20020,2)],setup="continuation",reasoning="independent")
        p.submit(size=3,reasoning="entry")
        assert p.view()["analysis"] is None
        assert not p.view()["practice"]["trade"]["decisions"]
        clock[0]=stamp(knowledge(1))
        p.step_candle()
        first=report(a,"replay",knowledge(1))
        assert first["summary"]["trade_count"]==1
        assert first["rows"][0]["metrics"]["open_quantity"]==2
        assert first["rows"][0]["decision_snapshot_id"]==store.latest_snapshot_at(sid,T)["snapshot_id"]
        assert first["rows"][0]["decision_snapshot_id"]!=store.latest_snapshot_at(sid,at(5))["snapshot_id"]
        assert first["rows"][0]["realized_events"]==[]
        clock[0]=stamp(knowledge(2))
        p.step_candle()
        clock[0]=stamp(knowledge(3))
        p.step_candle()
        before=report(a,"replay",knowledge(3))
        assert value(before,"gross")==Decimal("11.50")
        assert value(before,"net")==Decimal("10.80")
        assert before["summary"]["realized_exit_count"]==1
        assert len(before["rows"][0]["execution_costs"])==3
        assert before["rows"][0]["excursion"]["status"]=="unavailable"
        clock[0]=stamp(knowledge(4))
        p.step_candle()
        assert p.view()["practice"]["ambiguities"][-1]["assumed"]["policy"]=="stop_first"
        after=report(a,"replay",knowledge(4))
        assert after["rows"]==before["rows"]
        assert after["summary"]==before["summary"]
        assert report(a,"replay",knowledge(1))==first
        assert report(a,"replay",T)["rows"]==[]  # no wall-clock journal entries backdated
        assert value(report(a,"actual",knowledge(4)),"gross")==20
        assert [r["trade_id"] for r in report(a,"actual",knowledge(4))["rows"]]==[actual]
        h=report(a,"hypothetical",knowledge(4))
        assert [r["trade_id"] for r in h["rows"]]==[hypothetical]
        assert h["summary"]["trade_count"]==0
        assert h["rows"][0]["realized_events"]==[]
        p.seek(T)
        assert p.view()["practice"] is None
        assert p.view()["analysis"] is None
        assert report(a,"replay",knowledge(4))==after # research report intentionally not cursor-scoped
        p.seek(at(240))
        assert report(a,"replay",knowledge(4))==after
        aid=p.attempt_id
    with SessionStorage(tmp_path) as store:
        p=BlindPractice(store,attempt_id=aid)
        assert report(PerformanceAnalytics(p.journal),"replay",knowledge(4))==after

def test_guided_closed_trade_and_cutoff(tmp_path,monkeypatch):
    clock=[stamp(knowledge(0))]
    monkeypatch.setattr("src.trading_journal.now",lambda:clock[0])
    with SessionStorage(tmp_path) as store:
        sid=populate(store)
        p=BlindPractice(store,sid,start=T,commission_per_contract=0,fee_per_contract=0)
        p.set_mode("guided")
        p.create_trade(direction="long",entry=20004,stop=19990,size=1,setup="continuation")
        p.submit(size=1)
        clock[0]=stamp(knowledge(1))
        p.step_candle()
        assert p.view()["practice"]["decisions"][-1]["assisted"]
        p.submit(size=1,exit=True,reasoning="manual exit")
        a=PerformanceAnalytics(p.journal)
        first=report(a,"replay",knowledge(1))
        clock[0]=stamp(knowledge(2))
        p.step_candle()
        closed=report(a,"replay",knowledge(2))
        assert closed["summary"]["closed_count"]==1
        assert closed["summary"]["realized_exit_count"]==1
        row=closed["rows"][0]
        assert row["metrics"]==p.view()["practice"]["trade"]["metrics"]
        assert row["decision_snapshot_id"]==store.latest_snapshot_at(sid,T)["snapshot_id"]
        assert len(row["execution_costs"])==2
        assert value(closed,"gross")==Decimal("1")
        assert value(closed,"net")==Decimal("1")
        assert report(a,"replay",knowledge(1))==first
        clock[0]=stamp(knowledge(3))
        p.note("late reflection",observations=["followed_plan"])
        assert report(a,"replay",knowledge(2))==closed
        assert report(a,"replay",knowledge(3))["rows"][0]["user_reported_followed_plan"]
        assert a.longitudinal(category="replay",cutoff_utc=knowledge(3))["periods"][0]["summary"]["trade_count"]==1
