"""Focused synthetic cross-layer reproductions, no provider calls."""
import pandas as pd
from datetime import datetime, timezone, timedelta
from confluence_zones import build_confluence_zones
from trade_planner import _trigger_zone
from src.live_first_analysis import _scenario_key
from structure import load_strategy_config
from src.live_projectx import ConnectionManager, CandleStore, active_instrument

def rows():
    return pd.DataFrame({"timestamp":pd.date_range("2026-12-10T14:30:00Z", periods=2, freq="min"),
        "high":[20002,20002],"low":[20000,20000],"close":[20001,20001],"pdl":[19990,19990]})

def test_reproduce_f010_unchanged_zone_different_scenario():
    df=rows()
    cfg=load_strategy_config()
    ids=[]
    zones=[]
    for n in (1,2):
        cutoff=df.iloc[n-1]["timestamp"]+pd.Timedelta(minutes=1)
        z=build_confluence_zones(df.iloc[:n],cfg,as_of=cutoff).iloc[0].to_dict()
        trigger=_trigger_zone({"support_resistance":{"strongest_support":z}},"long",20001)
        candidate={"direction":"long","setup":{"family":"continuation","subtype":"displacement_break_retest_continuation"},"trigger":trigger}
        ids.append(_scenario_key("synthetic-session",candidate,cutoff.isoformat()))
        zones.append(trigger)
    assert zones[0]["zone"]==zones[1]["zone"]=={"lower":19990.0,"upper":19990.0}
    assert zones[0]["source"]!=zones[1]["source"]
    assert ids[0]!=ids[1]  # defect reproduction, not desired behavior

def test_reproduce_f011_inactive_fvg_resurrected_as_active():
    df=rows().drop(columns=["pdl"])
    df["nearest_active_bullish_fvg_lower"]=[19990,None]
    df["nearest_active_bullish_fvg_upper"]=[19991,None]
    cutoff=df.iloc[-1]["timestamp"]+pd.Timedelta(minutes=1)
    zones=build_confluence_zones(df,load_strategy_config(),as_of=cutoff)
    assert df.iloc[-1][["nearest_active_bullish_fvg_lower","nearest_active_bullish_fvg_upper"]].isna().all()
    assert len(zones)==1
    assert zones.iloc[0]["zone_lower"]==19990
    assert zones.iloc[0]["zone_upper"]==19991
    assert zones.iloc[0]["mitigation_state"]=="active_fvg"

def test_f012_single_step_only_consumes_one_event():
    t=datetime(2026,12,10,14,30,tzinfo=timezone.utc)
    cid="CON.F.US.MNQ.Z26"
    inst=active_instrument([dict(id=cid,name="MNQZ26",symbolId="F.US.MNQ",activeContract=True,tickSize=.25,tickValue=.5)])
    class Rest:
        def authenticate(self): return "synthetic"
    class Hub:
        def __init__(self): self.events=list(range(20))
        def poll(self):
            n=self.events.pop(0)
            ts=t+timedelta(milliseconds=n)
            return ("GatewayTrade",[cid,dict(symbolId="F.US.MNQ",timestamp=ts.isoformat(),price=20000,volume=1,type=0)],ts)
    m=ConnectionManager(Rest(),clock=lambda:t+timedelta(seconds=1),monotonic=lambda:100)
    m.hub=Hub();m.store=CandleStore(inst);m.session_token="synthetic"
    m.next_discover=m.next_reconcile=float("inf");m.connection="connected"
    m.step()
    assert len(m.hub.events)==19
    assert len(m.store.trades)==1
