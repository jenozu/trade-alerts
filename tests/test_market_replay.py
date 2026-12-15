"""Synthetic only: replay permissions, playback and simulator acceptance tests."""
from copy import deepcopy
from decimal import Decimal
import json
import pytest

from examples.live_first_market_replay import T, at, bar, populate
from src.blind_practice import BlindPractice
from src.market_replay import MarketReplay, ReplayError
from src.session_storage import SessionStorage
from src.trading_journal import TradingJournal
from src.live_contracts import TIMEFRAMES
try:
    from src.live_contracts import session_bucket
except ImportError:  # contracts before CME session alignment (pinned-application CI job)
    session_bucket = None
from datetime import datetime
from tests.fixtures.live_first.generate import instrument


@pytest.fixture
def recorded(tmp_path):
    with SessionStorage(tmp_path) as store:
        yield store, populate(store)


def practice(store,sid,**kwargs):
    p = BlindPractice(store,sid,start=T,**kwargs)
    p.create_trade(direction="long",entry=20004,stop=19990,size=3,
                   targets=[(20010,1),(20020,2)],reasoning="independent")
    return p


def test_blind_default_and_revision(recorded):
    store,sid = recorded
    r = MarketReplay(store,sid,start=T)
    v = r.view()
    assert v["analysis"] is None
    assert len(v["candles"]) == 1
    original = r.reveal_analysis()["analysis"]
    assert original["revision"] == 0
    r.seek(at(5))
    assert r.view()["analysis"]["revision"] == 1
    r.seek(T)
    assert r.view()["analysis"] is None
    assert r.reveal_analysis()["analysis"] == original
    assert r.view()["assisted"]


def test_provisional_and_same_timestamp(recorded):
    store,sid = recorded
    r = MarketReplay(store,sid,start=T)
    r.step_event()  # hidden snapshot revision is skipped
    assert r.cursor == at(15).replace("+00:00",".000000+00:00")
    assert r.view()["candles"][-1]["completed"] is False
    r.step_candle()
    assert r.view()["candles"][-1]["completed"] is True
    r.step_candle()  # 1m at 14:30, 5m arrives later in same timestamp
    seq = r.sequence
    r.set_timeframe("5m")
    assert r.view()["candles"] == []
    r.step_event()
    assert len(r.view()["candles"]) == 1
    r.seek(at(120),through_sequence=seq)
    assert r.view()["candles"] == []
    r.seek(at(120))
    assert r.view()["candles"][0]["completed"]


def test_all_timeframes_are_publication_gated(tmp_path):
    with SessionStorage(tmp_path) as store:
        sid = "six"
        store.start_session(sid,instrument(),"2026-12-10",at(-1))
        for tf,n in TIMEFRAMES.items():
            offset = -60*n
            if tf == "4h" and session_bucket:  # CME session boundary (02:00 ET here)
                offset = int((session_bucket("4h", datetime.fromisoformat(at(offset)))[0]
                              - datetime.fromisoformat(T)).total_seconds())
            c = bar(offset,20000,20002,19998,20001,tf=tf)
            store.append_candle(sid,c,available_at_utc=T)
        store.end_session(sid,at(1))
        r = MarketReplay(store,sid,start=at(-1))
        for tf in TIMEFRAMES:
            r.set_timeframe(tf)
            assert not r.view()["candles"]
        for tf in TIMEFRAMES:
            r.step_event()
            r.set_timeframe(tf)
            assert len(r.view()["candles"]) == 1


def test_play_pause_and_speed_determinism(recorded):
    store,sid = recorded
    a,b = [MarketReplay(store,sid,start=T) for _ in range(2)]
    a.set_speed(2)
    a.play()
    a.advance(15)
    a.pause()
    saved = a.view()
    assert a.advance(500) == saved
    a.play()
    a.advance(15)
    b.play()
    b.advance(60)
    assert (a.cursor,a.sequence,a.view()["candles"]) == (b.cursor,b.sequence,b.view()["candles"])
    a.reset()
    assert a.view()["candles"] == MarketReplay(store,sid,start=T).view()["candles"]
    with pytest.raises(ReplayError):
        a.set_speed(float("nan"))
    with pytest.raises(ReplayError):
        a.seek(at(120),through_sequence=0)


def test_review_permissions(recorded):
    store,sid = recorded
    r = MarketReplay(store,sid,start=T)
    with pytest.raises(ReplayError):
        r.review(reveal_future=True)
    r.set_mode("guided")
    assert r.view()["analysis"]["provenance"]["analysis_origin"] == "manual_example"
    r.set_mode("review")
    assert r.review()["hindsight"] is None
    assert r.review()["actual"] is None
    result = r.review(reveal_future=True,reveal_actual=True)
    assert len(result["hindsight"]["candles"]) > len(result["decision_time"]["candles"])
    assert result["actual"]["events"] == []
    r.set_mode("blind")
    assert r.view()["analysis"] is None
    assert r.view()["hindsight_exposed"]


def test_partial_fills_metrics_and_ambiguity(recorded):
    store,sid = recorded
    p = practice(store,sid,max_fill_per_bar=2,slippage_ticks=1,
                 commission_per_contract=".25",fee_per_contract=".10")
    p.submit(size=3,reasoning="market")
    p.step_candle()
    assert p.view()["practice"]["trade"]["metrics"]["open_quantity"] == 2
    p.step_candle()
    assert p.view()["practice"]["trade"]["metrics"]["open_quantity"] == 3
    p.step_candle()
    t = p.view()["practice"]["trade"]
    assert [f["quantity"] for f in t["fills"]] == [2,1,1]
    assert Decimal(t["metrics"]["gross_realized_usd"]) == Decimal("11.50")
    assert Decimal(t["metrics"]["net_realized_usd"]) == Decimal("10.80")
    assert Decimal(t["metrics"]["initial_planned_risk_usd"]) == 84
    assert t["metrics"]["open_quantity"] == 2
    p.step_candle()
    v = p.view()["practice"]
    assert v["trade"]["fills"] == t["fills"]
    assert v["ambiguities"][-1]["assumed"]["policy"] == "stop_first"
    assert "NOT A CONFIRMED" in v["ambiguities"][-1]["label"]
    assert v["blocked"]
    assert TradingJournal(store).list(category="actual") == []
    assert len(TradingJournal(store).list(category="replay")) == 1


def test_blind_feedback_does_not_reveal_confirmation(recorded):
    store,sid = recorded
    p = practice(store,sid)
    p.submit(size=1)
    v = p.view()["practice"]
    assert "confirmation_at_entries" not in v
    assert not v["trade"]["decisions"]
    assert all("snapshot_id" not in d and not d["assisted"] for d in v["decisions"])
    p.reveal_analysis()
    p.note("saw assistant",observations=["followed_plan"])
    v = p.view()["practice"]
    assert v["decisions"][-1]["assisted"]
    assert v["decisions"][-1]["snapshot_id"]
    assert v["trade"]["notes"][0]["observations"] == ["followed_plan"]


def test_backward_seek_is_read_only_and_new_attempt(recorded):
    store,sid = recorded
    p = practice(store,sid)
    p.submit(size=1)
    p.step_candle()
    t = p.view()["practice"]["trade"]
    p.seek(T)
    assert p.view()["practice"] is None
    with pytest.raises(ReplayError,match="rewound"):
        p.submit(size=1)
    p.step_candle()
    assert p.view()["practice"]["trade"] == t
    assert len(p.journal.history(t["trade_id"])) > 0
    q = p.new_attempt(start=T)
    assert q.attempt_id != p.attempt_id
    assert q.view()["practice"]["repeat_recording"]
    q.create_trade(direction="short",entry=20004,stop=20020,size=1)
    q.submit(size=1)
    assert len(p.journal.list(category="replay")) == 2


def test_short_manual_exit_and_stop_adjustment(recorded):
    store,sid = recorded
    p = BlindPractice(store,sid,start=T,slippage_ticks=1)
    p.create_trade(direction="short",entry=20004,stop=20020,size=2)
    p.submit(size=2)
    p.step_candle()
    p.adjust_stop(20016,reasoning="manual stop")
    p.submit(size=1,exit=True,reasoning="reduce")
    p.step_candle()
    p.submit(size=1,exit=True)
    p.step_candle()
    t = p.view()["practice"]["trade"]
    assert t["metrics"]["status"] == "closed"
    assert t["metrics"]["net_realized_usd"] is None
    assert [f["side"] for f in t["fills"]] == ["sell","buy","buy"]
    assert Decimal(t["metrics"]["gross_realized_usd"]) < 0
    assert len(t["stops"]) == 1


def test_limit_requires_penetration_and_cancel(recorded):
    store,sid = recorded
    p = practice(store,sid,slippage_ticks=0)
    order = p.submit(size=1,kind="limit",limit=20003)
    p.step_candle()  # exact touch, no fill
    assert p.view()["practice"]["trade"]["fills"] == []
    p.cancel(order)
    p.submit(size=1,kind="limit",limit=20005)
    p.step_candle()
    assert p.view()["practice"]["trade"]["fills"][0]["price"] == "20005"


@pytest.mark.parametrize("case",["missing","interruption","late"])
def test_data_failure_blocks_execution(tmp_path,case):
    with SessionStorage(tmp_path) as store:
        sid = populate(store,**{case:True})
        p = practice(store,sid)
        p.submit(size=1)
        p.seek(at(240))
        assert p.view()["practice"]["blocked"]
        fills = p.view()["practice"]["trade"]["fills"]
        assert len(fills) == (0 if case=="late" else 1)
        if case == "missing":
            assert p.view()["missing_intervals"]
        if case == "interruption":
            assert p.view()["feed_interruptions"]


def test_restart_and_stale_handle(tmp_path):
    with SessionStorage(tmp_path) as store:
        sid = populate(store)
        p = practice(store,sid)
        p.submit(size=1)
        p.step_candle()
        aid = p.attempt_id
        t = p.view()["practice"]["trade"]
    with SessionStorage(tmp_path) as store:
        p = BlindPractice(store,attempt_id=aid)
        assert p.view()["practice"]["trade"] == t
        q = BlindPractice(store,attempt_id=aid)
        p.note("persisted")
        with pytest.raises(ReplayError,match="advanced elsewhere"):
            q.note("stale")
        p.seek(T)
    with SessionStorage(tmp_path) as store:
        p = BlindPractice(store,attempt_id=aid)
        assert p.view()["practice"] is None
        p.step_candle()
        assert len(p.view()["practice"]["trade"]["fills"]) == 1


def test_contract_isolation(tmp_path):
    with SessionStorage(tmp_path) as store:
        sid = populate(store)
        store.start_session("other",instrument("2027-03"),"2026-12-10",T)
        c = bar(0,20000,20001,19999,20000)
        c["instrument"] = instrument("2027-03")
        store.append_candle("other",c,available_at_utc=at(60))
        r = MarketReplay(store,sid,start=T)
        assert r.instrument["contract_id"] != c["instrument"]["contract_id"]
        assert all(x["instrument"]==r.instrument for x in r.view()["candles"])
        p = practice(store,sid)
        with pytest.raises(ReplayError,match="session mismatch"):
            BlindPractice(store,"other",attempt_id=p.attempt_id)


def test_hindsight_blocks_new_decisions(recorded):
    store,sid = recorded
    p = practice(store,sid)
    p.set_mode("review")
    result = p.review(reveal_future=True)
    assert result["practice_hindsight"]["decisions"]
    p.set_mode("blind")
    with pytest.raises(ReplayError,match="hindsight"):
        p.submit(size=1)


def test_review_seek_cannot_resume_blind_attempt(recorded):
    store,sid = recorded
    p = practice(store,sid)
    p.submit(size=1)
    p.set_mode("review")
    p.seek(at(120))
    assert p.view()["hindsight_exposed"]
    assert p.journal.list(category="replay")[0]["fills"] == []
    p.seek(T)
    p.set_mode("blind")
    with pytest.raises(ReplayError,match="hindsight"):
        p.submit(size=1)


def test_review_comparison_is_sequence_bounded(recorded):
    store,sid = recorded
    p = practice(store,sid)
    p.submit(size=1)
    p.step_candle()
    p.note("later decision")
    p.seek(T)
    p.set_mode("review")
    result = p.review()
    assert result["practice_at_cursor"] is None
    assert len(result["decision_time_comparison"]) == 2
    assert all(x["analysis"]["revision"] == 0 for x in result["decision_time_comparison"])
