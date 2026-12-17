"""Deterministic SYNTHETIC MNQ only; never imported by production.

All example states are manually authored UI/contract cases, NOT strategy output.
Run python -m tests.fixtures.live_first.generate OUTPUT_DIRECTORY.
"""
from __future__ import annotations

import json
import sys
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from src.live_contracts import (
    CONTRACT_TYPE, SCHEMA_VERSION, TIMEFRAMES, SNR_VERSION, stable_drawing_id, digest,
    validate_snapshot, validate_snapshot_sequence, validate_candle_series,
    validate_event_sequence, session_bucket, candle_close,
)

ET = ZoneInfo("America/New_York")
UTC = timezone.utc
DAY = datetime(2026, 12, 10, tzinfo=ET)
CASES = {
    # direction, family, state, HTF, LTF, minute-close offsets (ticks from opening base)
    "bullish_continuation": ("long","continuation","ENTRY VALID","bullish","bullish",[0,8,20,44,24,48,72]),
    "bearish_continuation": ("short","continuation","ENTRY VALID","bearish","bearish",[0,-8,-20,-44,-24,-48,-72]),
    "bullish_reversal": ("long","reversal","ENTRY VALID","bearish","bullish",[0,-12,-36,24,8,32,56]),
    "bearish_reversal": ("short","reversal","ENTRY VALID","bullish","bearish",[0,12,36,-24,-8,-32,-56]),
    "countertrend_retracement": ("short","retracement","WATCH","bullish","bearish",[0,16,32,20,12,0,-8]),
    "neutral_chop": (None,None,"WAIT","neutral","neutral",[0,4,-4,4,-4,0,4]),
    "timeframe_disagreement": ("long","continuation","WATCH","bearish","bullish",[0,-8,-16,4,12,20,24]),
    "strong_momentum": ("long","continuation","WATCH","bullish","bullish",[0,24,48,72,96,120,144]),
    "weakening_momentum": ("long","continuation","WATCH","bullish","bullish",[0,32,56,72,80,84,84]),
    "sweep_without_reversal": ("long","reversal","WATCH","bearish","neutral",[0,-12,-48,-8,-12,-16,-20]),
    "displacement_valid_retest": ("long","continuation","ENTRY VALID","bullish","bullish",[0,8,48,52,24,28,56]),
    "failed_retest": ("long","continuation","INVALIDATED","bullish","bearish",[0,8,48,24,-12,-32,-48]),
    "setup_invalidation": ("short","reversal","INVALIDATED","bearish","bullish",[0,24,-32,-16,8,40,64]),
    "target_reached": ("long","continuation","ENTRY VALID","bullish","bullish",[0,8,48,24,56,100,160]),
    "insufficient_evidence": (None,None,"NO ANALYSIS",None,None,[0,0,4,0,-4,0,4]),
}


def iso(t):
    return t.astimezone(UTC).isoformat()


def instrument(quarter="2026-12"):
    return {"symbol":"MNQ","contract_id":"SYNTH:MNQ:"+quarter,
            "contract_name":"MNQZ26" if quarter=="2026-12" else "MNQH27",
            "tick_size":0.25,"tick_value":0.5,"point_multiplier":2,
            "currency":"USD","rollover_id":"synthetic-"+quarter,
            "data_source":"synthetic","metadata_verified":False}


def candle(start, open_ticks, close_ticks, tf="1m", completed=True, received=None, inst=None, volume=100):
    i = inst or instrument()
    end = candle_close(tf, start)
    known = received or (end if completed else start+timedelta(seconds=15))
    return {"instrument":deepcopy(i),"timeframe":tf,"open_utc":iso(start),"close_utc":iso(end),
            "available_at_utc":iso(known),"received_at_utc":iso(known),"completed":completed,
            "open":open_ticks/4,"close":close_ticks/4,"high":(max(open_ticks,close_ticks)+4)/4,
            "low":(min(open_ticks,close_ticks)-4)/4,"volume":volume}


def exchange_open(t):
    local=t.astimezone(ET)
    return (local.weekday()<5 and not (local.hour==17 or
            (local.weekday()==4 and local.hour>=17))) or (local.weekday()==6 and local.hour>=18)


def history(case="bullish_continuation"):
    """Twelve calendar days, session breaks, same exact contract, deterministic tick path."""
    direction,family,state,htf,ltf,offsets=CASES[case]
    start=(DAY-timedelta(days=12)).astimezone(UTC)
    end=(DAY+timedelta(hours=9,minutes=37)).astimezone(UTC)
    opening=(DAY+timedelta(hours=9,minutes=30)).astimezone(UTC)
    p=80000
    n=0
    rows=[]
    while start<end:
        if exchange_open(start):
            if start>=opening:
                if start==opening:
                    base=p
                q=base+offsets[int((start-opening).total_seconds()//60)]
            else:
                drift=1 if htf=="bullish" else -1 if htf=="bearish" else 0
                q=p+drift+((n%7)-3)
            rows.append(candle(start,p,q,volume=100+n%19))
            p=q
            n+=1
        start+=timedelta(minutes=1)
    return rows


def aggregate_complete(rows, timeframe):
    """Fixture-only full buckets on the shared CME session buckets (UTC buckets
    for 1m..1h; 18:00 ET anchored 4h with a 3h final bucket). Not a resampler."""
    if timeframe=="1m":
        return deepcopy(rows)
    buckets={}
    for c in rows:
        bounds=session_bucket(timeframe,datetime.fromisoformat(c["open_utc"]))
        if bounds is not None:
            buckets.setdefault(bounds,[]).append(c)
    result=[]
    for (start,end),group in sorted(buckets.items()):
        if len(group)!=int((end-start).total_seconds()//60):
            continue
        first,last=group[0],group[-1]
        result.append({**deepcopy(first),"timeframe":timeframe,"close_utc":last["close_utc"],
                       "available_at_utc":last["available_at_utc"],"received_at_utc":last["received_at_utc"],
                       "high":max(c["high"] for c in group),"low":min(c["low"] for c in group),
                       "close":last["close"],"volume":sum(c["volume"] for c in group)})
    return result


def level(id,kind,lo,hi,t,tf="1m",status="active"):
    return {"id":id,"kind":kind,"label":id.replace("_"," "),"timeframe":tf,
            "zone":{"lower":lo,"upper":hi},"source":"synthetic_manual_example",
            "status":status,"available_at_utc":iso(t)}


def obs(id,kind,t,completed=True):
    return {"id":id,"kind":kind,"description":kind.replace("_"," "),
            "observed_at_utc":iso(t),"available_at_utc":iso(t),"completed":completed}


def unavailable_snr(tf, availability="warmup"):
    return {"timeframe":tf,"value":None,"direction":None,"slope":None,"change":None,
            "history":[],"candle_utc":None,"available_at_utc":None,"completed":None,
            "availability":availability,"calculation_version":SNR_VERSION}


def snapshot(case, rows, cutoff, sequence, final=False):
    direction,family,state,htf,ltf,offsets=CASES[case]
    known=[c for c in rows if datetime.fromisoformat(c["received_at_utc"])<=cutoff]
    last=known[-1]
    p=last["close"]
    i=instrument()
    session_id="synthetic:2026-12-10:"+case
    feed={"connection":"connected","freshness":"fresh","last_received_utc":last["received_at_utc"],
          "age_seconds":(cutoff-datetime.fromisoformat(last["received_at_utc"])).total_seconds(),
          "completed_age_seconds":(cutoff-datetime.fromisoformat(last["close_utc"])).total_seconds(),
          "max_completed_age_seconds":90,"reason":None,"warnings":[]}
    pm_start=DAY+timedelta(hours=4)
    pm_end=DAY+timedelta(hours=9,minutes=30)
    pm=[c for c in known if pm_start<=datetime.fromisoformat(c["open_utc"])<pm_end]
    levels=[level("pmh","premarket_high",max(c["high"] for c in pm),max(c["high"] for c in pm),cutoff,"session",
                  "final" if cutoff>=pm_end else "developing"),
            level("pml","premarket_low",min(c["low"] for c in pm),min(c["low"] for c in pm),cutoff,"session",
                  "final" if cutoff>=pm_end else "developing")]
    for prefix,kind,start,end in (
        ("pd","prior_rth",DAY-timedelta(days=1)+timedelta(hours=9,minutes=30),DAY-timedelta(days=1)+timedelta(hours=16)),
        ("on","overnight",DAY-timedelta(days=1)+timedelta(hours=18),pm_end)):
        segment=[c for c in known if start<=datetime.fromisoformat(c["open_utc"])<end]
        if segment:
            for suffix,field,fn in (("h","high",max),("l","low",min)):
                v=fn(c[field] for c in segment)
                levels.append(level(prefix+suffix,kind+"_"+field,v,v,cutoff,"session","final" if cutoff>=end else "developing"))
    # Explicitly illustrative structure/plan, not algorithmically detected.
    evidence=[]
    preferred=None
    alternative=None
    drawings=[]
    targets=[]
    fvg=[]
    if direction is not None:
        sign=1 if direction=="long" else -1
        base=next(c["open"] for c in rows if c["open_utc"]==iso(pm_end)) if final else p
        entry=base+sign*6
        lo,hi=entry-0.5,entry+0.5
        stop=lo-8 if sign==1 else hi+8
        target_prices=[entry+sign*19,entry+sign*37]
        targets=[level("structural_objective_"+str(n+1),"swing_objective",v,v,cutoff,"15m") for n,v in enumerate(target_prices)]
        fvg=[level("example_fvg","fair_value_gap",lo,hi,cutoff,"1m")]
        setup=state if final else "WAIT"
        names=["liquidity_sweep","opposite_displacement","mss","retest_hold"] if family=="reversal" else ["displacement","acceptance","retest_hold","micro_bos"]
        completed_count=len(names) if setup=="ENTRY VALID" else 1 if final else 0
        if final and case=="sweep_without_reversal":
            completed_count=1
        for idx,name in enumerate(names[:completed_count]):
            evidence.append(obs("e"+str(idx),name,cutoff))
        if final and case in ("weakening_momentum","target_reached","failed_retest","setup_invalidation"):
            evidence.append(obs("observation",case,cutoff))
        preferred={"id":session_id+":preferred","direction":direction,"family":family,"preference":"preferred",
                   "state":setup,"evidence_ids":[x["id"] for x in evidence],"htf_context":htf,
                   "ltf_momentum":ltf,"confirmations":[{"id":name,"description":name.replace("_"," "),
                   "status":"completed" if idx<completed_count else "outstanding",
                   "evidence_id":"e"+str(idx) if idx<completed_count else None} for idx,name in enumerate(names)],
                   "entry_zone":{"lower":lo,"upper":hi},"stop_loss":stop,"targets":targets,
                   "invalidation_conditions":["structural stop level breached"],
                   "risk_distance_points":9.0,"risk_warnings":["illustrative plan, no execution"]}
        alternative={**deepcopy(preferred),"id":session_id+":alternative","direction":"short" if sign==1 else "long",
                     "preference":"alternative","family":"reversal","state":"WAIT","evidence_ids":[],
                     "confirmations":[{"id":"opposite_confirmation","description":"opposite evidence needed","status":"outstanding","evidence_id":None}],
                     "entry_zone":None,"stop_loss":None,"targets":[],"risk_distance_points":None}
        for item in levels+targets+fvg:
            typ="horizontal_line" if item["zone"]["lower"]==item["zone"]["upper"] else "zone"
            drawings.append({"id":stable_drawing_id(i,session_id,item["id"],typ),"type":typ,
                             "label":item["label"],"zone":deepcopy(item["zone"]),"timeframe":item["timeframe"],
                             "scenario_id":preferred["id"] if item in targets or item in fvg else None,
                             "source":"synthetic_manual_example","status":"active","available_at_utc":iso(cutoff)})
    tf={k:{"structure":None,"snr":unavailable_snr(k,"unavailable")} for k in TIMEFRAMES}
    # Six-frame illustrative signed values: deliberately not calculated from candles.
    if final and case not in ("insufficient_evidence","neutral_chop"):
        for k in TIMEFRAMES:
            group=aggregate_complete(known,k)
            if not group:
                continue
            bar=group[-1]
            v=3.5 if (ltf if k in ("1m","5m") else htf)=="bullish" else -3.5 if (ltf if k in ("1m","5m") else htf)=="bearish" else 0
            if case=="weakening_momentum" and k=="1m":
                v=1.5
            tf[k]["structure"]=obs("structure:"+k,"illustrative_"+(ltf if k in ("1m","5m") else htf),cutoff)
            tf[k]["snr"]={**unavailable_snr(k),"value":v,"direction":"bullish" if v>1.25 else "bearish" if v<-1.25 else "neutral",
                          "candle_utc":bar["open_utc"],"available_at_utc":bar["available_at_utc"],
                          "completed":True,"availability":"available"}
            if len(group)>=2:
                earlier=group[-2]
                old=3.5 if case=="weakening_momentum" and k=="1m" else v
                tf[k]["snr"].update(history=[{"candle_utc":earlier["open_utc"],"available_at_utc":earlier["available_at_utc"],"value":old}],
                                    change=v-old,slope=v-old)
    local=cutoff.astimezone(ET)
    return validate_snapshot({
        "contract_type":CONTRACT_TYPE,"schema_version":SCHEMA_VERSION,
        "snapshot_id":session_id+":"+str(sequence),"session_id":session_id,"sequence":sequence,
        "revision":0,"supersedes_id":None,"as_of_utc":iso(cutoff),"analysis_at_utc":iso(cutoff),
        "session_et":{"timezone":"America/New_York","timestamp":local.isoformat(),
                      "trading_date":local.date().isoformat(),"phase":"premarket" if cutoff<pm_end else "rth"},
        "instrument":i,"feed":feed,"last_completed_candle":last,"provisional_candle":None,
        "timeframes":tf,"htf_context":htf,"ltf_momentum":ltf,"alignment":None if htf is None else "aligned" if htf==ltf else "disagreement",
        "levels":levels,"liquidity":deepcopy(levels),"fair_value_gaps":fvg,"support_resistance":deepcopy(fvg) if fvg else None,
        "draw_on_liquidity":targets[-1] if targets else None,"preferred_scenario":preferred,
        "alternative_scenario":alternative,"setup_state":state if final else "WAIT","drawings":drawings,
        "warnings":["SYNTHETIC; MANUAL EXPECTED STATE; NOT ENGINE OUTPUT"],"observations":evidence,
        "provenance":{"analysis_origin":"manual_example","strategy_version":"not_executed",
                      "config_version":"fixture-v1","dataset_id":session_id}})


def session_snapshots(case,rows):
    times=[(7,0),(9,0),(9,25),(9,28),(9,29),(9,30),(9,37)]
    result=[snapshot(case,rows,(DAY+timedelta(hours=h,minutes=m)).astimezone(UTC),n+1,n==len(times)-1)
            for n,(h,m) in enumerate(times)]
    validate_snapshot_sequence(result)
    return result


def integrity_cases(rows,snapshots):
    """Raw adverse inputs are explicitly not normalized/valid.
    Snapshot variants are isolated copies, not one publication stream.
    """
    a,b,c=deepcopy(rows[-3:])
    last=deepcopy(snapshots[-1])
    def blocked(reason,connection="connected",freshness="degraded"):
        s=deepcopy(last)
        s["snapshot_id"]+=":"+reason
        s["feed"].update(connection=connection,freshness=freshness,reason=reason,warnings=[reason])
        s["setup_state"]="NO ANALYSIS"
        for k in ("preferred_scenario","alternative_scenario"):
            s[k]=None
        s["drawings"]=[]
        s["warnings"].append(reason)
        return validate_snapshot(s)
    stale=blocked("stale",freshness="stale")
    stale["feed"]["last_received_utc"]=a["received_at_utc"]
    stale["feed"]["age_seconds"]=(datetime.fromisoformat(stale["as_of_utc"])-datetime.fromisoformat(a["received_at_utc"])).total_seconds()
    stale["last_completed_candle"]=a
    stale["feed"]["completed_age_seconds"]=stale["feed"]["age_seconds"]
    mismatch=deepcopy(c)
    mismatch["instrument"]["symbol"]="NQ"
    rolled=deepcopy(c)
    rolled["instrument"]=instrument("2027-03")
    developing=candle(datetime.fromisoformat(last["as_of_utc"]),int(c["close"]*4),int(c["close"]*4)+2,completed=False)
    warm=blocked("warmup")
    for tf in TIMEFRAMES:
        warm["timeframes"][tf]["snr"]=unavailable_snr(tf)
    missing=deepcopy(warm)
    missing["snapshot_id"]+=":missing_snr"
    for tf in TIMEFRAMES:
        missing["timeframes"][tf]["snr"]=unavailable_snr(tf,"missing")
    rev=deepcopy(last)
    rev.update(snapshot_id=last["snapshot_id"]+":revision",sequence=last["sequence"]+1,revision=1,
               supersedes_id=last["snapshot_id"],analysis_at_utc=iso(datetime.fromisoformat(last["analysis_at_utc"])+timedelta(seconds=5)))
    provisional=deepcopy(last)
    new_cutoff=developing["received_at_utc"]
    provisional.update(snapshot_id=last["snapshot_id"]+":provisional", sequence=last["sequence"]+1,
                       as_of_utc=new_cutoff,analysis_at_utc=new_cutoff,provisional_candle=developing,
                       setup_state="READY")
    provisional["session_et"]["timestamp"]=datetime.fromisoformat(new_cutoff).astimezone(ET).isoformat()
    provisional["feed"].update(last_received_utc=new_cutoff,age_seconds=0,completed_age_seconds=15)
    provisional["preferred_scenario"]["state"]="READY"
    check=provisional["preferred_scenario"]["confirmations"][-1]
    check.update(status="outstanding",evidence_id=None)
    provisional["observations"].append(obs("provisional_retest","provisional_retest",datetime.fromisoformat(new_cutoff),False))
    return {"provisional_snapshot":validate_snapshot(provisional),"missing_candles":[a,c],"duplicate_candles":[a,b,b,c],"out_of_order":[a,c,b],
            "instrument_mismatch":[a,mismatch],"rollover_mixed_invalid":[a,rolled],
            "rollover_new_contract":[rolled],"developing_candle":developing,
            "stale_snapshot":validate_snapshot(stale),"disconnected_snapshot":blocked("disconnect","disconnected","stale"),
            "reconnecting_snapshot":blocked("reconnect","reconnecting"),"reconnected_snapshot":last,
            "warmup_snapshot":validate_snapshot(warm),"missing_snr_snapshot":validate_snapshot(missing),
            "invalid_snapshot_order":[snapshots[1],snapshots[0]],
            "restart_recovery_stream":snapshots+[rev]}


def recording_examples(snapshot):
    i=snapshot["instrument"]
    t=datetime.fromisoformat(snapshot["as_of_utc"])
    events=[]
    for n,kind in enumerate(("feed","snapshot","restart","practice_trade","journal_note","coach_review"),1):
        stamp=iso(t+timedelta(seconds=n))
        details={"message":"synthetic "+kind}
        if kind=="snapshot":
            details={"snapshot_digest":digest(snapshot)}
        elif kind=="restart":
            details={"last_snapshot_id":snapshot["snapshot_id"],"last_snapshot_sequence":snapshot["sequence"]}
        elif kind=="coach_review":
            details={"message":"synthetic educational note","evidence_snapshot_ids":[snapshot["snapshot_id"]],
                     "evidence_event_ids":[events[-1]["event_id"]]}
        elif kind=="practice_trade":
            details={"side":"buy","quantity":2,"price":snapshot["last_completed_candle"]["close"],"fees_usd":None,"reason":"practice"}
        events.append({"contract_type":CONTRACT_TYPE,"schema_version":SCHEMA_VERSION,"event_id":"synthetic-event:"+str(n),
                       "session_id":snapshot["session_id"],"sequence":n,"kind":kind,"occurred_at_utc":stamp,
                       "available_at_utc":stamp,"instrument":deepcopy(i),"origin":"practice" if kind=="practice_trade" else "synthetic",
                       "snapshot_id":snapshot["snapshot_id"],"related_event_id":events[-1]["event_id"] if events else None,
                       "trade_id":"synthetic-practice:1" if n>=4 else None,
                       "details":details})
    validate_event_sequence(events,i)
    return events


def write_json(path,value):
    path.write_text(json.dumps(value,indent=2,sort_keys=True,allow_nan=False)+"\n",encoding="utf-8")


def generate(output):
    output=Path(output)
    output.mkdir(parents=True,exist_ok=True)
    manifest={"source":"SYNTHETIC ONLY","contract_type":CONTRACT_TYPE,"schema_version":SCHEMA_VERSION,"analysis_origin":"manual_example","cases":{}}
    for case in CASES:
        rows=history(case)
        snaps=session_snapshots(case,rows)
        folder=output/case
        folder.mkdir(exist_ok=True)
        for tf in TIMEFRAMES:
            bars=aggregate_complete(rows,tf)
            validate_candle_series(bars,instrument(),tf)
            with (folder/(tf+".jsonl")).open("w",encoding="utf-8") as f:
                for bar in bars:
                    f.write(json.dumps(bar,sort_keys=True,allow_nan=False)+"\n")
        write_json(folder/"snapshots.json",snaps)
        manifest["cases"][case]={"snapshot_count":len(snaps),"minute_count":len(rows)}
        if case=="bullish_continuation":
            write_json(output/"integrity_cases.json",integrity_cases(rows,snaps))
            write_json(output/"recording_events.json",recording_examples(snaps[-1]))
    write_json(output/"manifest.json",manifest)


if __name__=="__main__":
    if len(sys.argv)!=2:
        raise SystemExit("usage: python -m tests.fixtures.live_first.generate OUTPUT_DIRECTORY")
    generate(sys.argv[1])
