"""Independent synthetic recording/financial/replay audit probes."""
from copy import deepcopy
from datetime import datetime,timedelta
from decimal import Decimal
import pytest
from src.session_storage import SessionStorage
from src.trading_journal import TradingJournal
from src.performance_analytics import excursions
from src.market_replay import MarketReplay,ReplayError
from src.blind_practice import BlindPractice
from src.trading_coach import TradingCoach
from tests.fixtures.live_first.generate import instrument
from examples.live_first_market_replay import T,at,bar,populate
from tests.test_session_storage import ready,revised

def trade(j,direction="long"):
    return j.create(category="replay",instrument=instrument(),direction=direction,
        planned_at=at(-1),planned_entry=20000,planned_stop=19980 if direction=="long" else 20020,planned_quantity=3)

def add(j,t,side,q,px,seconds,commission=0,fees=0):
    return j.add_fill(t,side=side,quantity=q,price=px,executed_at=at(seconds),commission=commission,fees=fees)

@pytest.mark.parametrize("direction",["long","short"])
def test_independent_fifo_cost_and_risk(tmp_path,direction):
    with SessionStorage(tmp_path) as s:
        j=TradingJournal(s);t=trade(j,direction)
        sign=1 if direction=="long" else -1
        entry,exit=("buy","sell") if sign==1 else ("sell","buy")
        add(j,t,entry,2,20000,0,commission=1,fees=1)
        add(j,t,entry,1,20000+sign*4,1,commission=1,fees=0)
        add(j,t,exit,1,20000+sign*10,2,commission=1,fees=0)
        m=j.get(t)["metrics"]
        assert Decimal(m["gross_realized_usd"])==20 and Decimal(m["net_realized_usd"])==18
        assert m["open_quantity"]==2
        add(j,t,exit,2,20000+sign*8,3,commission=2,fees=1)
        m=j.get(t)["metrics"]
        # FIFO points: 10 + 8 + (8-4) = 22; $44 gross, $7 costs.
        assert Decimal(m["gross_realized_usd"])==44
        assert Decimal(m["net_realized_usd"])==37
        assert Decimal(m["initial_planned_risk_usd"])==120
        assert Decimal(m["actual_opening_risk_at_original_stop_usd"])==128
        assert m["open_quantity"]==0 and m["peak_position_quantity"]==3

def test_unknown_fee_not_zero(tmp_path):
    with SessionStorage(tmp_path) as s:
        j=TradingJournal(s);t=trade(j)
        add(j,t,"buy",1,20000,0,fees=None)
        add(j,t,"sell",1,20000.25,1)
        m=j.get(t)["metrics"]
        assert Decimal(m["gross_realized_usd"])==Decimal(".50")
        assert m["net_realized_usd"] is None

def test_publication_revision_causal(tmp_path):
    a=ready();b=revised(a);sid=a["session_id"]
    with SessionStorage(tmp_path) as s:
        s.append_snapshot(a);s.append_snapshot(b)
        assert s.latest_snapshot_at(sid,a["analysis_at_utc"])==a
        assert s.latest_snapshot_at(sid,b["analysis_at_utc"])==b
        assert s.latest_snapshot_at(sid,b["analysis_at_utc"],through_sequence=1)==a
        assert s.verify(sid)=={"events":2,"snapshots":2}

def test_reproduce_f013_graceful_close_no_gap(tmp_path):
    with SessionStorage(tmp_path) as s:
        s.start_session("audit",instrument(),"2026-12-10",at(-60))
        s.append_candle("audit",bar(-60,20000,20001,19999,20000),available_at_utc=T)
    with SessionStorage(tmp_path,recovery_at_utc=at(120)) as s:
        s.append_candle("audit",bar(120,20000,20001,19999,20000),available_at_utc=at(180))
        assert len(s.candles_at("audit",at(180)))==2
        assert s.gaps_at("audit",at(180))==[]
        assert not s.recovery_state("audit")["strategy_state_restored"]

def test_reproduce_f014_stop_after_exit(tmp_path):
    with SessionStorage(tmp_path) as s:
        j=TradingJournal(s);t=trade(j)
        add(j,t,"buy",1,20000,0)
        j.add_stop(t,changed_at=at(120),stop=19990)
        add(j,t,"sell",1,20005,60)
        v=j.get(t)
        assert v["metrics"]["status"]=="closed"
        assert v["stops"][0]["changed_at"]>v["metrics"]["exit_at"]

def test_f015_scaleout_excursions_unavailable(tmp_path):
    with SessionStorage(tmp_path) as s:
        j=TradingJournal(s);t=trade(j)
        add(j,t,"buy",2,20000,0)
        add(j,t,"sell",1,20004,60)
        add(j,t,"sell",1,20006,120)
        x=excursions(j.get(t),[bar(0,20000,20005,19998,20004),bar(60,20004,20007,20003,20006)],at(180))
        assert x["status"]=="unavailable" and "scale-out" in x["reason"]

def test_single_position_excursion_bounds(tmp_path):
    with SessionStorage(tmp_path) as s:
        j=TradingJournal(s);t=trade(j)
        add(j,t,"buy",2,20000,10)
        add(j,t,"sell",2,20004,130)
        bars=[bar(0,20000,20020,19990,20001),bar(60,20001,20008,19997,20003),bar(120,20003,20030,19980,20004)]
        x=excursions(j.get(t),bars,at(180))
        assert x["status"]=="bounded_candle_estimate"
        assert x["mfe_points"]=={"lower":"8","upper":"30"}
        assert x["mae_points"]=={"lower":"3","upper":"20"}
        assert Decimal(x["mfe_usd"]["lower"])==32
        assert Decimal(x["giveback_usd"]["upper"])==104

def test_reproduce_f016_late_publication_blocks_practice(tmp_path):
    with SessionStorage(tmp_path) as s:
        sid="late-publication"
        s.start_session(sid,instrument(),"2026-12-10",at(-60))
        s.append_candle(sid,bar(-60,20000,20001,19999,20000),available_at_utc=T)
        s.append_candle(sid,bar(0,20000,20001,19999,20000),available_at_utc=at(62))
        s.end_session(sid,at(63))
        p=BlindPractice(s,sid,start=T,slippage_ticks=0)
        p.create_trade(direction="long",entry=20000,stop=19980,size=1)
        p.submit(size=1)
        p.step_candle()
        v=p.view()["practice"]
        assert v["blocked"]=="late completed candle: intrabar execution unavailable"
        assert v["trade"]["fills"]==[]

def test_blind_snapshot_hidden_and_review_explicit(tmp_path):
    with SessionStorage(tmp_path) as s:
        sid=populate(s)
        p=BlindPractice(s,sid,start=T)
        p.create_trade(direction="long",entry=20004,stop=19990,size=1)
        v=p.view()
        assert v["analysis"] is None
        assert v["practice"]["trade"]["decisions"]=={}
        assert "snapshot_id" not in v["practice"]["decisions"][0]
        with pytest.raises(ReplayError):
            p.review(reveal_future=True)
        p.set_mode("review")
        assert p.review()["hindsight"] is None
        assert p.review(reveal_future=True)["hindsight"] is not None
        p.set_mode("blind")
        with pytest.raises(ReplayError,match="hindsight"):
            p.submit(size=1)

def test_s005_corrected_simulator_fill_retains_provenance(tmp_path):
    with SessionStorage(tmp_path) as s:
        sid=populate(s)
        p=BlindPractice(s,sid,start=T)
        p.create_trade(direction="long",entry=20004,stop=19990,size=1)
        p.submit(size=1);p.step_candle()
        t=p.view()["practice"]["trade"]
        f=t["fills"][0]
        j=TradingJournal(s)
        corrected=Decimal(f["price"])+Decimal(".25")
        j.correct_fill(t["trade_id"],f["fill_id"],price=corrected,correction_reason="synthetic audit correction")
        p.set_mode("review")
        report=TradingCoach(j).replay_attempt_review(p,reveal_future=True)
        reviewed=report["practice"]["execution_review"]["fills"][0]
        assert Decimal(reviewed["price"])==corrected
        assert reviewed["provenance"]==f["provenance"]
