"""Independent synthetic audit probes; passing reproduction != requirement pass."""
from datetime import datetime, timedelta, timezone
from fractions import Fraction
import pytest
from src.signed_snr import calculate_signed_snr
from src.live_first_analysis import ContinuousAnalysis
from src.live_contracts import ContractError
from structure import load_strategy_config
from sessions import load_sessions_config

INSTRUMENT = dict(symbol="MNQ", contract_id="SYNTH:MNQ:2026-12",
    contract_name="MNQZ26", tick_size=.25, tick_value=.5, point_multiplier=2,
    currency="USD", rollover_id="audit-synthetic", data_source="synthetic",
    metadata_verified=False)
START = datetime(2026,12,10,14,30,tzinfo=timezone.utc)

def bar(i, o, h, l, c, receipt=None):
    start = START + timedelta(minutes=i)
    end = start + timedelta(minutes=1)
    return dict(instrument=dict(INSTRUMENT), timeframe="1m",
        open_utc=start.isoformat(), close_utc=end.isoformat(),
        available_at_utc=end.isoformat(), received_at_utc=(receipt or end).isoformat(),
        completed=True, open=o, high=h, low=l, close=c, volume=10)

@pytest.mark.parametrize("sign",[1,-1])
def test_independent_fraction_wilder_oracle(sign):
    rows=[]
    for i in range(40):
        c=20000+sign*(i*2+(i%5)*.25)
        o=c-sign*.5
        rows.append(bar(i,o,max(o,c)+.25*(1+i%4),min(o,c)-.5,c))
    tr=[]
    for i,r in enumerate(rows):
        h,l=Fraction(r["high"]),Fraction(r["low"])
        p=Fraction(rows[i-1]["close"]) if i else None
        tr.append(h-l if p is None else max(h-l,abs(h-p),abs(l-p)))
    # Closed-form RMA: seed contributes (13/14)^n, each later TR its own weight.
    seed=sum(tr[:14])/14
    for i in (14,15,20,39):
        decay=Fraction(13,14)
        atr=seed*decay**(i-13)+sum(tr[j]*decay**(i-j)/14 for j in range(14,i+1))
        expected=(Fraction(rows[i]["close"])-Fraction(rows[i-14]["close"]))/atr
        got=calculate_signed_snr(rows,instrument=INSTRUMENT,timeframe="1m",
            as_of_utc=rows[i]["close_utc"])["completed"]
        assert got["value"]==pytest.approx(float(expected),rel=1e-12)
        assert got["direction"]==("bullish" if expected>Fraction(5,4) else "bearish" if expected<-Fraction(5,4) else "neutral")
        assert got["completed"] is True

def test_reproduce_f001_gap_backfill_rejected():
    engine=ContinuousAnalysis(INSTRUMENT,load_strategy_config(),load_sessions_config(),
        dataset_id="audit-gap",max_completed_age_seconds=90,analysis_origin="engine_reconstructed")
    a=bar(0,20000,20001,19999,20000)
    c=bar(2,20000,20001,19999,20000)
    first=engine.update([a,c],as_of_utc=c["close_utc"])
    assert first["feed"]["freshness"]=="degraded"
    cutoff=START+timedelta(minutes=3,seconds=10)
    b=bar(1,20000,20001,19999,20000,receipt=cutoff)
    with pytest.raises(ContractError,match="completed history changed or truncated"):
        engine.update([a,b,c],as_of_utc=cutoff.isoformat())
    assert engine.history[-1]==first


# Component candle-derived probes. Prior structure and liquidity levels are
# explicitly supplied test context, not mocked confirmation flags.
import pandas as pd
from src.live_first_runtime import aggregate, Orchestrator
from src.live_projectx import CandleStore, FeedError, active_instrument
from liquidity import enrich_liquidity_features
from fvg import enrich_fvg_features
from structure import (add_displacement, build_displacement_settings,
    build_structure_settings, detect_structure_breaks, deduplicate_breaks,
    classify_structure_events, add_core_sequence_flags, add_fvg_structure_sequences,
    add_production_setup_sequences)
from trade_planner import _confirmation_criteria
from resample import resample_timeframe
from data_clock import filter_as_of

def feature_rows(sign, failed=False):
    base=[(100,100.5,99.75,100.25)]*25
    base += [(100,100.5,98.5,100.25),(100.25,104.25,100.25,104),
             (104,104.5,103.25,104.25)]
    base += [(103.5,103.75,99.75,100) if failed else (104.25,104.5,102,103.5)]
    if sign==-1:
        base=[(200-o,200-l,200-h,200-c) for o,h,l,c in base]
    frame=pd.DataFrame(base,columns=["open","high","low","close"])
    frame["timestamp"]=pd.date_range(START,periods=len(frame),freq="min")
    frame["volume"]=100
    frame["active_internal_swing_high"]=102 if sign==1 else 101
    frame["active_internal_swing_low"]=99 if sign==1 else 98
    frame["pdl"]=99 if sign==1 else float("nan")
    frame["pdh"]=101 if sign==-1 else float("nan")
    return frame

def component_chain(frame, sign, family):
    cfg=load_strategy_config()
    frame=frame.copy()
    frame["internal_structure_trend"]=("bearish" if sign==1 else "bullish") if family=="reversal" else "neutral"
    result=enrich_liquidity_features(frame,cfg)
    result,_=enrich_fvg_features(result,cfg)
    result=add_displacement(result,settings=build_displacement_settings(cfg))
    settings=build_structure_settings(cfg)
    result=detect_structure_breaks(result,settings=settings)
    result=deduplicate_breaks(result)
    result=classify_structure_events(result,settings=settings)
    result=add_core_sequence_flags(result)
    result=add_fvg_structure_sequences(result)
    # Explicit component interface: actual candle-derived break and displacement,
    # not a claim of parity with separate richer production structure-state module.
    for d in ("bullish","bearish"):
        result[d+"_displacement_structure_break_event"]=result[d+"_structure_break_event"] & result[d+"_displacement"]
    return add_production_setup_sequences(result)

@pytest.mark.parametrize("sign",[1,-1])
@pytest.mark.parametrize("family",["reversal","continuation"])
@pytest.mark.parametrize("failed",[False,True])
def test_component_candle_confirmation(sign,family,failed):
    direction="bullish" if sign==1 else "bearish"
    result=component_chain(feature_rows(sign,failed),sign,family)
    assert bool(result.loc[25,("sell" if sign==1 else "buy")+"_side_liquidity_sweep"])
    assert bool(result.loc[26,direction+"_displacement"])
    assert bool(result.loc[26,direction+"_structure_break_event"])
    assert bool(result.loc[27,direction+"_fvg_created"])
    assert not bool(result.loc[27,direction+"_"+family+"_sequence"])
    assert bool(result.loc[28,direction+"_fvg_retest_hold"]) is (not failed)
    assert bool(result.loc[28,direction+"_"+family+"_sequence"]) is (not failed)
    if family=="continuation" and not failed:
        assert not result[direction+"_bos"].any()
        # Reproduces F-004 at planner boundary from candle-derived sequence.
        criteria,eligible=_confirmation_criteria(
            {"structure":{direction+"_continuation_sequence":bool(result.loc[28,direction+"_continuation_sequence"]),
                          direction+"_bos":False,"recent_"+direction+"_bos":False}},
            "long" if sign==1 else "short","continuation",True)
        assert eligible and next(c for c in criteria if c["criterion"]=="micro_bos")["satisfied"]

@pytest.mark.parametrize("sign",[1,-1])
def test_component_future_candle_perturbation(sign):
    a=feature_rows(sign)
    prefix=a.iloc[:28].copy()
    a.loc[28,["open","high","low","close"]]=[100,150,50,100]
    columns=[("bullish" if sign==1 else "bearish")+suffix for suffix in
        ("_fvg_created","_fvg_retest_hold","_core_sequence","_reversal_sequence","_continuation_sequence")]
    pd.testing.assert_frame_equal(component_chain(prefix,sign,"reversal")[columns],
        component_chain(a,sign,"reversal").iloc[:28][columns].reset_index(drop=True))

def test_utc_aggregation_cutoff_and_late_receipt():
    rows=[bar(i,20000+i,20002+i,19999+i,20001+i) for i in range(5)]
    late=START+timedelta(minutes=5,seconds=7)
    rows[0]["received_at_utc"]=late.isoformat()
    frames,previews,_=aggregate(rows,None,INSTRUMENT,late.isoformat(),())
    c=frames["5m"][0]
    assert (c["open"],c["high"],c["low"],c["close"],c["volume"])==(20000,20006,19999,20005,50)
    assert c["received_at_utc"]==late.isoformat() and c["completed"]
    with pytest.raises(ContractError):
        aggregate(rows,None,INSTRUMENT,(late-timedelta(seconds=1)).isoformat(),())
    df=pd.DataFrame([dict(timestamp=pd.Timestamp(c["open_utc"]),**{k:c[k] for k in ("open","high","low","close","volume")}) for c in rows])
    five=resample_timeframe(df,"5m").dataframe
    assert filter_as_of(five,as_of=START+timedelta(minutes=4,seconds=59)).empty
    assert len(filter_as_of(five,as_of=START+timedelta(minutes=5)))==1

CID="CON.F.US.MNQ.Z26"
def provider_store():
    return CandleStore(active_instrument([dict(id=CID,name="MNQZ26",symbolId="F.US.MNQ",
        activeContract=True,tickSize=.25,tickValue=.5)]))

def raw(i):
    return dict(t=(START+timedelta(minutes=i)).isoformat(),o=20000,h=20001,l=19999,c=20000,v=10)

def test_reproduce_f001_provider_store_backfill():
    s=provider_store()
    end=START+timedelta(minutes=3)
    s.reconcile([raw(0),raw(2)],start=START,end=end,received=end)
    before=s.completed(end)
    with pytest.raises(FeedError,match="completed_prefix_changed"):
        s.reconcile([raw(1)],start=START,end=end,received=end+timedelta(seconds=1))
    assert s.correction and s.completed(end+timedelta(seconds=1))==before

def test_reproduce_f005_partial_quote():
    s=provider_store()
    s.ingest("GatewayQuote",[CID,dict(symbol="F.US.MNQ",timestamp=START.isoformat(),
        lastPrice=20000,bestBid=19999.75,bestAsk=20000.25)],START)
    t=START+timedelta(seconds=1)
    with pytest.raises(KeyError,match="lastPrice"):
        s.ingest("GatewayQuote",[CID,dict(symbol="F.US.MNQ",timestamp=t.isoformat(),bestBid=20000)],t)

def test_reproduce_f006_trade_batch():
    s=provider_store()
    t=START+timedelta(seconds=1)
    trades=[dict(symbolId="F.US.MNQ",timestamp=t.isoformat(),price=p,volume=1,type=0) for p in (20000,20000.25)]
    with pytest.raises(FeedError,match="invalid_event_shape"):
        s.ingest("GatewayTrade",[CID,trades],t)


from trade_planner import _attempt_candidate, _settings
from swings import enrich_swings
from bias import combine_hierarchical_bias
from fvg_state import build_fvg_objects, materialize_fvg_state_as_of
from tests.fixtures.live_first.generate import history, DAY, iso

def test_reproduce_f002_primary_only_rejected():
    state={"instrument":{"latest_price":20000},
           "support_resistance":{"strongest_support":{"zone_lower":20000,"zone_upper":20000}},
           "levels":{"nearest_important_swing_low":19980},
           "draw_on_liquidity":{"primary":{"direction":"long","price":20060,"target_type":"pdh"}},
           "scores":{"long":{"raw_score":80,"band":"high"}}}
    candidate,reasons=_attempt_candidate(state,"long",_settings(load_strategy_config()))
    assert candidate is None
    assert "tp1_market_objective_unavailable_before_primary_dol" in reasons

def test_pivot_confirmation_delay_from_candles():
    highs=[101,102,105,103,102,101]
    df=pd.DataFrame({"timestamp":pd.date_range(START,periods=len(highs),freq="min"),
       "open":[100]*len(highs),"high":highs,"low":[99]*len(highs),"close":[100]*len(highs)})
    cfg=load_strategy_config()
    first=enrich_swings(df.iloc[:4],cfg)
    full=enrich_swings(df,cfg)
    assert not first["internal_swing_high_confirmed"].any()
    assert full.index[full["internal_swing_high_confirmed"]].tolist()==[4]
    assert full.loc[4,"internal_swing_high_price"]==105
    assert full.loc[4,"internal_swing_high_pivot_time"]==df.loc[2,"timestamp"]

def test_hierarchical_bias_manual_weight_oracle():
    df=pd.DataFrame([{"bias_1h":"bearish","bias_30m":"bullish","bias_15m":"bullish",
                      "bias_4h":"bullish","bias_1d":"bullish"},
                     {"bias_1h":"bullish","bias_30m":"bearish","bias_15m":"neutral",
                      "bias_4h":"bearish","bias_1d":"bearish"}])
    result=combine_hierarchical_bias(df,config=load_strategy_config())
    assert result["intraday_bias"].tolist()==["neutral","bullish"]
    assert result["intraday_bias_score"].tolist()==[0,1]
    assert result["macro_bias"].tolist()==["bullish","bearish"]
    assert result["macro_intraday_conflict"].tolist()==[False,True]

def test_s004_fvg_asof_raw_future_fields_exposure():
    rows=feature_rows(1,True)
    objects=build_fvg_objects(rows,load_strategy_config(),timeframe="1m")
    cutoff=rows.loc[27,"timestamp"]+pd.Timedelta(minutes=1)
    view=materialize_fvg_state_as_of(objects,as_of=cutoff)
    target=view[(view["direction"]=="bullish") & (view["creation_time"]==rows.loc[27,"timestamp"])].iloc[0]
    assert target["state_as_of"]=="active"
    assert target["mitigation_percentage_as_of"]==0
    # Output exposes raw future timestamps even though the derived as-of state is correct.
    assert pd.Timestamp(target["inverse_fvg_time"])>cutoff

@pytest.mark.parametrize("case",["bullish_continuation","bearish_continuation","bullish_reversal","bearish_reversal"])
def test_full_engine_future_suffix_invariance(case):
    # Shared deterministic candles, not manual scenario dictionaries. Case names
    # are generator labels, not expected production outcomes.
    start=DAY-timedelta(days=2)+timedelta(hours=18)
    rows=[x for x in history(case) if datetime.fromisoformat(x["open_utc"])>=start]
    inst=rows[0]["instrument"]
    gap=(iso(DAY-timedelta(days=1)+timedelta(hours=17)),
         iso(DAY-timedelta(days=1)+timedelta(hours=18)))
    cutoff=iso(DAY+timedelta(hours=9,minutes=31))
    def build():
        return ContinuousAnalysis(inst,load_strategy_config(),load_sessions_config(),
           dataset_id="audit-full-engine-"+case,max_completed_age_seconds=90,
           approved_gaps=[gap],analysis_origin="engine_reconstructed")
    a=next(build().replay(rows,[cutoff]))
    perturbed=[dict(x) for x in rows]
    for c in perturbed:
        if c["received_at_utc"]>cutoff:
            c.update(open=20000,high=20100,low=19900,close=20000)
    b=next(build().replay(perturbed,[cutoff]))
    assert a==b
    assert a["feed"]["freshness"]=="fresh", a["warnings"]
    assert a["setup_state"]!="ENTRY VALID"  # first engine observation cannot satisfy all stages
    print("audit full-engine first opening observation",case,a["setup_state"])


from src.live_projectx import ConnectionManager
from live_setup_state import _invalidated
from time import perf_counter

def test_reproduce_f001_connection_manager_stops_retrying():
    s=provider_store()
    end=START+timedelta(minutes=3)
    s.reconcile([raw(0),raw(2)],start=START,end=end,received=end)
    class Rest:
        def authenticate(self): return "synthetic-token"
        def retrieve_bars(self,**kwargs): return [raw(1)]
    class Hub:
        closed=False
        def close(self): self.closed=True
    manager=ConnectionManager(Rest(),clock=lambda:end+timedelta(seconds=1),monotonic=lambda:100.0)
    hub=Hub()
    manager.store=s
    manager.hub=hub
    manager.session_token="synthetic-token"
    manager.next_discover=float("inf")
    manager.next_reconcile=0
    manager.connection="connected"
    manager.step()
    assert s.correction and hub.closed
    assert manager.connection=="disconnected"
    assert manager.retry_at==float("inf")
    assert manager.reason=="completed_prefix_changed"
    manager.step()
    assert manager.retry_at==float("inf")

def test_reproduce_f001_runtime_changed_prefix_blocks_replacement():
    a=bar(0,20000,20001,19999,20000)
    c=bar(2,20000,20001,19999,20000)
    runtime=Orchestrator("synthetic",approved_gaps=[(a["close_utc"],c["open_utc"])])
    def view(rows,cutoff):
        return dict(instrument=INSTRUMENT,generation=1,as_of_utc=cutoff,
            completed=rows,provisional=None,feed=dict(freshness="fresh",connection="connected",
            max_completed_age_seconds=90))
    runtime.consume(view([a,c],c["close_utc"]))
    assert len(runtime.prefix)==2
    old=runtime.engine
    before=old.history
    cutoff=START+timedelta(minutes=3,seconds=1)
    b=bar(1,20000,20001,19999,20000,receipt=cutoff)
    runtime.consume(view([a,b,c],cutoff.isoformat()))
    assert runtime.failed and runtime.last_error=="prefix_changed_restart_required"
    assert runtime.engine is old and old.history==before
    assert runtime.publication.get()["bundle"] is None

def test_reproduce_f008_advertised_invalidation_not_bound():
    # Explicit state-machine boundary probe; not an assertion about all live
    # upstream flags or an approved rule that every DOL flip invalidates.
    candidate={"stop_loss":{"price":19980},"invalidation_criteria":[
        {"criterion":"trigger_retest_fails"},{"criterion":"directional_thesis_flips"}]}
    legacy={"instrument":{"latest_price":20000},"structure":{
        "bullish_structure_reclaim_event":True,"bullish_failed_retest":True},
        "draw_on_liquidity":{"direction":"bearish"}}
    assert not _invalidated({"direction":"long"},candidate,legacy)

@pytest.mark.parametrize("case",["bullish_continuation","bearish_continuation","bullish_reversal","bearish_reversal"])
def test_full_engine_sequential_opening_diagnostic(case):
    # This is an exploratory safety and visibility diagnostic, not golden
    # profitable setup labeling; record actual states instead of forcing entry.
    start=DAY-timedelta(days=2)+timedelta(hours=18)
    rows=[x for x in history(case) if datetime.fromisoformat(x["open_utc"])>=start]
    gap=(iso(DAY-timedelta(days=1)+timedelta(hours=17)),
         iso(DAY-timedelta(days=1)+timedelta(hours=18)))
    engine=ContinuousAnalysis(rows[0]["instrument"],load_strategy_config(),load_sessions_config(),
        dataset_id="audit-sequential-"+case,max_completed_age_seconds=90,
        approved_gaps=[gap],analysis_origin="engine_reconstructed")
    cuts=[iso(DAY+timedelta(hours=9,minutes=m)) for m in (28,30,31,32,33,34,35,36,37)]
    t=perf_counter()
    states=[]
    for i,s in enumerate(engine.replay(rows,cuts)):
        assert s["feed"]["freshness"]=="fresh", s["warnings"]
        if i==0:
            assert s["levels"]
            assert s["preferred_scenario"] is None and s["alternative_scenario"] is None
            # F-009 reproduction: premarket levels but no conditional hypotheses.
        if s["setup_state"]=="ENTRY VALID":
            entries=[x for x in (s["preferred_scenario"],s["alternative_scenario"])
                     if x and x["state"]=="ENTRY VALID"]
            assert entries and all(all(c["status"]=="completed" for c in x["confirmations"]) for x in entries)
        states.append((cuts[i],s["setup_state"],
                       s["preferred_scenario"]["state"] if s["preferred_scenario"] else None,
                       s["alternative_scenario"]["state"] if s["alternative_scenario"] else None))
    print("AUDIT_SEQUENTIAL",case,states,"elapsed_s",round(perf_counter()-t,3))

def test_synthetic_12k_prefix_latency_diagnostic():
    rows=history("bullish_continuation")
    cutoff=iso(DAY+timedelta(hours=9,minutes=28))
    rows=[c for c in rows if c["received_at_utc"]<=cutoff][-12286:]
    gaps=[(a["close_utc"],b["open_utc"]) for a,b in zip(rows,rows[1:])
          if a["close_utc"]!=b["open_utc"]]
    e=ContinuousAnalysis(rows[0]["instrument"],load_strategy_config(),load_sessions_config(),
        dataset_id="audit-synthetic-latency",max_completed_age_seconds=90,
        approved_gaps=gaps,analysis_origin="engine_reconstructed")
    t=perf_counter()
    s=e.update(rows,as_of_utc=cutoff)
    print("AUDIT_LATENCY",len(rows),"engine_only_seconds",round(perf_counter()-t,3),
          "state",s["setup_state"],"freshness",s["feed"]["freshness"])
    assert s["feed"]["freshness"]=="fresh",s["warnings"]
