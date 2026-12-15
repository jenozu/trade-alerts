"""Independent synthetic aggregate and recorder-fault probes; no provider."""
from decimal import Decimal
from src.dashboard_workspace import Workspace,SyntheticRecorder
from src.session_storage import SessionStorage
from src.trading_journal import TradingJournal
from src.performance_analytics import PerformanceAnalytics
from src.live_first_runtime import Orchestrator
from src.live_first_sources import Synthetic
from examples.live_first_market_replay import at
from tests.fixtures.live_first.generate import instrument
from src.live_contracts import validate_snapshot
import pytest

CUTOFF="2099-01-01T00:00:00Z"
def d(x): return Decimal(x)
def val(x): return None if x["value"] is None else d(x["value"])
def new(j):
    return j.create(category="replay",instrument=instrument(),direction="long",planned_at=at(-60),planned_entry=20000,planned_stop=19990,planned_quantity=2)
def fill(j,t,side,qty,px,seconds,commission=1,fees=0):
    return j.add_fill(t,side=side,quantity=qty,price=px,executed_at=at(seconds),commission=commission,fees=fees)

def test_aggregate_oracle_win_loss_breakeven_open_partial(tmp_path):
    with SessionStorage(tmp_path) as s:
        j=TradingJournal(s)
        for sec,px in [(0,20010),(120,19995),(240,20000)]:
            t=new(j);fill(j,t,"buy",2,20000,sec);fill(j,t,"sell",2,px,sec+30)
        t=new(j);fill(j,t,"buy",2,20000,360,commission=2);fill(j,t,"sell",1,20005,390)
        a=PerformanceAnalytics(j).report(category="replay",cutoff_utc=CUTOFF)["summary"]
        assert a["trade_count"]==4 and a["closed_count"]==3 and a["open_count"]==1
        # Closed gross +40,-20,0; net +38,-22,-2. Open partial +10 gross, +8 net.
        assert val(a["gross"])==30 and val(a["net"])==22
        assert d(a["gross_outcomes"]["profit_factor"])==2
        assert float(a["net_outcomes"]["profit_factor"])==pytest.approx(38/24)
        assert float(a["gross_outcomes"]["win_rate"])==pytest.approx(1/3)
        assert a["gross_outcomes"]["breakeven"]==1
        assert float(val(a["gross_outcomes"]["expectancy"]))==pytest.approx(20/3)
        assert d(a["net_equity"]["maximum_drawdown_usd"])==24
        assert d(a["net_equity"]["cumulative_usd"])==22
        assert [d(x["realized_pnl_usd"]) for x in a["net_equity"]["points"]]==[38,16,14,22]

def test_browser_fixture_unknown_cost_makes_net_equity_unavailable(tmp_path):
    w=Workspace(tmp_path,demo=True)
    try:
        j=w.journal
        t=j.create(category="replay",instrument=instrument(),direction="long",planned_entry=20004,planned_stop=19990,planned_quantity=2)
        fill(j,t,"buy",2,20004,30,commission=None,fees=None)
        fill(j,t,"sell",2,20008,120,commission=None,fees=None)
        a=w.analytics.report(category="replay",cutoff_utc=CUTOFF)["summary"]
        assert a["closed_count"]==2 and val(a["gross"])==34 and val(a["net"]) is None
        assert [d(x["realized_pnl_usd"]) for x in a["gross_equity"]["points"]]==[20,34]
        assert [x["realized_pnl_usd"] for x in a["net_equity"]["points"]]==[None,None]
        assert a["net_equity"]["maximum_drawdown_usd"] is None
    finally: w.close()

def test_optional_recorder_failure_does_not_stop_synthetic_publication(tmp_path,monkeypatch):
    w=Workspace(tmp_path)
    source=Synthetic()
    recorder=SyntheticRecorder(w)
    runtime=Orchestrator(approved_gaps=source.gaps,recorder=recorder)
    seen=[]
    def failed(bundle):
        seen.append(bundle["snapshot"]["snapshot_id"]);raise OSError("synthetic disk fault")
    monkeypatch.setattr(w.store,"publish",failed)
    try:
        source.step();runtime.consume(source.view())
        a=runtime.publication.get()
        assert a["bundle"] is not None,(a,runtime.last_error)
        validate_snapshot(a["bundle"]["snapshot"],expected_namespace="synthetic")
        assert w.recording_status=="failed" and len(seen)==1
        source.step();runtime.consume(source.view())
        b=runtime.publication.get()
        assert b["bundle"] is not None,(b,runtime.last_error)
        assert b["bundle"]["snapshot"]["snapshot_id"]!=a["bundle"]["snapshot"]["snapshot_id"]
        assert w.recording_status=="failed" and len(seen)==1
    finally:
        runtime.close();source.close();w.close()
