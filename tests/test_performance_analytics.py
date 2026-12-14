"""Deterministic synthetic analytics; no live data or credentials."""
from datetime import datetime
from decimal import Decimal

import pytest

from src.performance_analytics import PerformanceAnalytics, excursions, trading_date, equity
from src.session_storage import SessionStorage, stamp
from src.trading_journal import TradingJournal, JournalError
from tests.test_trading_journal import create, add
from tests.test_session_storage import ready, later, T
from tests.fixtures.live_first.generate import candle

CUTOFF="2099-01-01T00:00:00Z"


def closed(j, direction="long", target=20010, q=2, secs=0, category="replay",
           costs=True, **kwargs):
    t=create(j,direction,category,**kwargs)
    side,exit=("buy","sell") if direction=="long" else ("sell","buy")
    add(j,t,side,q,20000,secs,commission=1 if costs else None,fees=0)
    add(j,t,exit,q,target,secs+30,commission=1,fees=0)
    return t


def val(d):
    return None if d["value"] is None else Decimal(d["value"])


def test_metrics_isolation_and_behavior(tmp_path):
    with SessionStorage(tmp_path) as storage:
        j=TradingJournal(storage)
        w=closed(j,setup="continuation",planned_at=later(-1),planned_entry=20000,
                 planned_stop=19990,planned_quantity=2)
        l=closed(j,"short",20005,secs=60)
        j.add_note(w,text="synthetic",observations=["fear_of_missing_out","fear_of_missing_out"])
        j.add_note(w,text="synthetic repeat",observations=["fear_of_missing_out"])
        closed(j,category="actual")
        create(j,category="hypothetical")
        a=PerformanceAnalytics(j)
        p=a.report(category="replay",cutoff_utc=CUTOFF,group_by="direction")
        s=p["summary"]
        assert s["trade_count"]==2 and len(p["groups"])==2
        assert val(s["gross"])==20 and val(s["net"])==16
        assert val(s["commissions"])==4 and val(s["fees"])==0
        assert Decimal(s["gross_outcomes"]["win_rate"])==Decimal(".5")
        assert Decimal(s["gross_outcomes"]["profit_factor"])==2
        assert val(s["gross_outcomes"]["expectancy"])==10
        assert Decimal(s["net_equity"]["maximum_drawdown_usd"])==22
        assert val(s["average_gross_r"])==1
        b=s["observations"]["fear_of_missing_out"]
        assert b["trade_count"]==1 and b["notes_with_tag"]==2 and b["sample_size"]==2
        assert b["net_outcomes"]["known_count"]==1 and s["small_sample"]
        assert a.report(category="actual",cutoff_utc=CUTOFF)["summary"]["trade_count"]==1
        assert a.report(category="hypothetical",cutoff_utc=CUTOFF)["summary"]["trade_count"]==0
        assert a.report(category="replay",cutoff_utc=CUTOFF,filters={"observation":"fear_of_missing_out",
             "family":"continuation","risk_min":40})["rows"][0]["trade_id"]==w
        assert a.report(category="replay",cutoff_utc=CUTOFF,filters={"date_from":"2026-12-11"})["rows"]==[]


def test_partial_exits_and_unknown_costs(tmp_path):
    with SessionStorage(tmp_path) as storage:
        j=TradingJournal(storage)
        t=create(j,category="replay")
        add(j,t,"buy",2,20000,commission=2,fees=0)
        add(j,t,"buy",1,20005,1,commission=1,fees=0)
        add(j,t,"sell",1,20010,2,commission=1,fees=0)
        a=PerformanceAnalytics(j)
        s=a.report(category="replay",cutoff_utc=CUTOFF)["summary"]
        assert s["open_count"]==1 and s["closed_count"]==0 and val(s["net"])==18
        add(j,t,"sell",2,20010,3,commission=None,fees=0)
        p=a.report(category="replay",cutoff_utc=CUTOFF)
        s=p["summary"]
        assert val(s["gross"])==50 and val(s["net"]) is None
        assert s["net"]["known_count"]==1 and s["net"]["sample_size"]==2
        assert s["net_equity"]["maximum_drawdown_usd"] is None
        assert s["gross_outcomes"]["profit_factor"] is None
        assert val(s["average_net_r"]) is None
        assert p["rows"][0]["excursion"]["status"]=="unavailable"


def test_cutoff_and_plan_evidence(tmp_path,monkeypatch):
    clock=[stamp(later(-2))]
    monkeypatch.setattr("src.trading_journal.now",lambda:clock[0])
    with SessionStorage(tmp_path) as storage:
        j=TradingJournal(storage)
        t=create(j,category="replay",planned_at=later(-2),planned_entry=20000,
                 planned_stop=19990,planned_quantity=1,setup="continuation")
        clock[0]=stamp(later(1))
        f=add(j,t,"buy",2,20000,1,commission=0,fees=0)
        a=PerformanceAnalytics(j)
        first=a.report(category="replay",cutoff_utc=later(1))
        assert first["rows"][0]["execution"]["checks"]["position_size"]["status"]=="confirmed_deviation"
        assert first["rows"][0]["execution"]["checks"]["opening_risk"]["status"]=="confirmed_deviation"
        assert first["rows"][0]["dimensions"]["confirmation_status"] is None
        clock[0]=stamp(later(60))
        add(j,t,"sell",2,19995,60,commission=0,fees=0)
        j.add_note(t,text="synthetic later",observations=["followed_plan"])
        assert a.report(category="replay",cutoff_utc=later(1))==first
        later_report=a.report(category="replay",cutoff_utc=later(60))
        assert later_report["rows"][0]["user_reported_followed_plan"]
        assert val(later_report["summary"]["gross"])==-20
        assert later_report["rows"][0]["execution"]["adherence"]=="confirmed_deviation"
        clock[0]=stamp(later(61))
        j.correct_fill(t,f,price=20001,correction_reason="synthetic")
        assert a.report(category="replay",cutoff_utc=later(60))==later_report


def test_snapshot_and_legacy_exclusion(tmp_path):
    s=ready()
    with SessionStorage(tmp_path) as storage:
        storage.append_snapshot(s)
        j=TradingJournal(storage)
        t=create(j,category="replay",setup="continuation")
        f=add(j,t,"buy",1,20000,1)
        j.associate(t,decision_id=f,decision_at=T,session_id=s["session_id"],snapshot_id=s["snapshot_id"])
        a=PerformanceAnalytics(j)
        row=a.report(category="replay",cutoff_utc=CUTOFF)["rows"][0]
        assert row["decision_snapshot_id"]==s["snapshot_id"]
        assert row["dimensions"]["snr_direction"]=="neutral"
        assert row["execution"]["checks"]["confirmation"]["status"]=="possible_deviation"
        assert row["execution"]["checks"]["entry_zone"]["status"]=="possible_deviation"
        # The recorder's legacy trade reader must never be called.
        storage.trades_at=lambda *a,**k: pytest.fail("legacy ledger read")
        assert a.report(category="replay",cutoff_utc=CUTOFF)["summary"]["trade_count"]==1
        j.correct_fill(t,f,price=20000.25,correction_reason="synthetic")
        assert a.report(category="replay",cutoff_utc=CUTOFF)["rows"][0]["decision_snapshot_id"] is None


@pytest.mark.parametrize("direction",["long","short"])
def test_excursion_bounds(tmp_path,direction):
    with SessionStorage(tmp_path) as storage:
        j=TradingJournal(storage)
        t=create(j,direction,"replay")
        side,exit=("buy","sell") if direction=="long" else ("sell","buy")
        add(j,t,side,2,20000,30)
        add(j,t,exit,2,20001,150)
        trade=j.get(t)
        bars=[candle(datetime.fromisoformat(later(n)),80000,80000,
                     inst=trade["instrument"]) for n in (0,60,120)]
        bars[0].update(high=20010,low=19990)
        bars[1].update(high=20004,low=19997)
        bars[2].update(high=20008,low=19992)
        e=excursions(trade,bars,CUTOFF)
        assert e["status"]=="bounded_candle_estimate"
        assert Decimal(e["mfe_points"]["upper"])==10
        assert Decimal(e["mfe_points"]["lower"])==(4 if direction=="long" else 3)
        assert Decimal(e["mae_points"]["lower"])==(3 if direction=="long" else 4)
        assert Decimal(e["mfe_usd"]["upper"])==40
        assert excursions(trade,bars[:-1],CUTOFF)["status"]=="unavailable"
        bars[0]["instrument"]["contract_id"]="SYNTH:MNQ:OTHER"
        with pytest.raises(ValueError,match="contract mismatch"):
            excursions(trade,bars,CUTOFF)


def test_dates_drawdown_and_periods(tmp_path):
    assert trading_date("2026-12-10T22:59:59Z")=="2026-12-10"
    assert trading_date("2026-12-10T23:00:00Z")=="2026-12-11"
    assert trading_date("2026-07-10T22:00:00Z")=="2026-07-11"
    with SessionStorage(tmp_path) as storage:
        j=TradingJournal(storage)
        t=create(j,category="replay")
        j.add_fill(t,side="buy",quantity=2,price=20000,executed_at="2026-12-10T22:59:00Z",commission=0,fees=0)
        j.add_fill(t,side="sell",quantity=1,price=20010,executed_at="2026-12-10T22:59:30Z",commission=0,fees=0)
        j.add_fill(t,side="sell",quantity=1,price=19995,executed_at="2026-12-10T23:01:00Z",commission=0,fees=0)
        a=PerformanceAnalytics(j)
        day=a.longitudinal(category="replay",cutoff_utc=CUTOFF)["periods"]
        assert [x["period"] for x in day]==["2026-12-10","2026-12-11"]
        assert [val(x["summary"]["gross"]) for x in day]==[20,-10]
        assert [x["summary"]["trade_count"] for x in day]==[1,0]
        assert day[1]["summary"]["closed_in_period"]==1
        for period,key in [("week","2026-12-07"),("month","2026-12")]:
            p=a.longitudinal(category="replay",cutoff_utc=CUTOFF,period=period)["periods"]
            assert p[0]["period"]==key and val(p[0]["summary"]["gross"])==10
        s=a.report(category="replay",cutoff_utc=CUTOFF)["summary"]
        assert Decimal(s["gross_equity"]["maximum_drawdown_usd"])==10
        assert len(equity([{"at":T,"gross":"10"},{"at":T,"gross":"-20"}],"gross")["points"])==1


def test_zero_risk_and_duplicates(tmp_path):
    with SessionStorage(tmp_path) as storage:
        j=TradingJournal(storage)
        with pytest.raises(JournalError):
            create(j,category="replay",planned_entry=20000,planned_stop=20000,planned_quantity=1)
        t=create(j,category="replay")
        f=add(j,t,"buy",1,20000,fill_id="unique",commission=0,fees=0)
        assert f==add(j,t,"buy",1,20000,fill_id="unique",commission=0,fees=0)
        add(j,t,"sell",1,20000,1,commission=0,fees=0)
        s=PerformanceAnalytics(j).report(category="replay",cutoff_utc=CUTOFF)["summary"]
        assert s["trade_count"]==1 and s["realized_exit_count"]==1
        assert s["gross_outcomes"]["breakeven"]==1
        assert s["gross_outcomes"]["profit_factor"] is None
        assert val(s["average_gross_r"]) is None


def test_storage_excursions_late_gap_and_cutoff(tmp_path,monkeypatch):
    clock=[stamp(later(1))]
    monkeypatch.setattr("src.trading_journal.now",lambda:clock[0])
    s=ready()
    with SessionStorage(tmp_path) as storage:
        storage.append_snapshot(s)
        j=TradingJournal(storage)
        t=create(j,category="replay",setup="continuation")
        f=add(j,t,"buy",1,20000,1,commission=0,fees=0)
        j.associate(t,decision_id=f,decision_at=T,session_id=s["session_id"],snapshot_id=s["snapshot_id"])
        clock[0]=stamp(later(90))
        add(j,t,"sell",1,20001,90,commission=0,fees=0)
        a=PerformanceAnalytics(j)
        for n in (0,60):
            c=candle(datetime.fromisoformat(later(n)),80000,80004,inst=s["instrument"])
            storage.append_candle(s["session_id"],c,available_at_utc=c["received_at_utc"])
        assert a.report(category="replay",cutoff_utc=later(90))["rows"][0]["excursion"]["status"]=="unavailable"
        complete=a.report(category="replay",cutoff_utc=later(120))
        assert complete["rows"][0]["excursion"]["status"]=="bounded_candle_estimate"
        assert a.report(category="replay",cutoff_utc=later(120),
                        filters={"snr_direction_1m":"neutral"})["summary"]["trade_count"]==1
        storage.record_gap(s["session_id"],start_utc=later(20),detected_utc=later(121),reason="synthetic gap")
        assert a.report(category="replay",cutoff_utc=later(120))==complete
        assert a.report(category="replay",cutoff_utc=later(121))["rows"][0]["excursion"]["reason"]=="recorded gap overlaps holding window"
