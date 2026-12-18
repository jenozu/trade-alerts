"""Deterministic synthetic UI cases from PR49's report_from_publication.
Run from the repository root. No runtime, clock, provider, or data recording.
Reuses the accepted synthetic test inputs at the pinned PR49 baseline.
"""
import copy
import json
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
# Match the existing runtime's top-level src imports in this standalone harness.
sys.path.insert(0, str(ROOT / "src"))
from src.premarket_scenario_wiring import report_from_publication
from src.live_first_analysis import CONTEXT_FIRST_WARNING, is_context_first

H = runpy.run_path(str(ROOT / "tests/test_premarket_scenario_report.py"))
snapshot, fixture_snr, ev, b01, sidecar = (H[k] for k in ("snapshot", "snr", "ev", "b01", "sidecar"))
CUT = H["CUT"]

# Each synthetic reading must be a completed candle at the frozen cutoff.
# Use the canonical close calculation, including the 4h session convention.
from datetime import datetime
from src.live_contracts import recorded_close, session_bucket, validate_snr, validate_snapshot

def snr(tf, value):
    opens = {"1m":"14:27", "5m":"14:20", "15m":"14:00", "30m":"13:30", "1h":"13:00", "4h":"07:00"}
    candle = datetime.fromisoformat(f"2026-12-10T{opens[tf]}:00+00:00")
    known = recorded_close(tf, candle)
    assert session_bucket(tf, candle) == (candle, known), tf
    assert candle < known <= datetime.fromisoformat(CUT), tf
    row = fixture_snr(tf, value, candle.isoformat(), known.isoformat())
    validate_snr(row, CUT)
    return row

def envelope(s, *, partial=False, historical=False, bad=None):
    sc = sidecar(s)
    windows = {
        "previous_day": ("2026-12-09T14:30:00+00:00", "2026-12-09T21:00:00+00:00", 390, 390),
        "london": ("2026-12-10T07:00:00+00:00", "2026-12-10T10:00:00+00:00", 180, 179),
        "overnight": ("2026-12-09T23:00:00+00:00", "2026-12-10T14:30:00+00:00", 928, 927),
        "premarket": ("2026-12-10T09:00:00+00:00", "2026-12-10T14:30:00+00:00", 328, 328),
    }
    for pair,(start,end,expected,observed) in windows.items():
        sc["readiness"][pair].update(start_utc=start,end_utc=end,expected_minutes=expected,
                                     observed_minutes=observed,missing_minutes=expected-observed,
                                     first_missing_utc=start if observed<expected else None)
    entries = [{"category":"levels","level":lv} for lv in sc.pop("levels")]
    if not partial:
        entries.append({"category":"support_resistance","level":dict(
            id="sr1",kind="support_resistance",label="Synthetic selected zone",timeframe="15m",
            zone=dict(lower=20000.,upper=20001.),source="synthetic-test",status="invalidated",
            available_at_utc="2026-12-10T14:00:00+00:00")})
        sc["structural_unavailable"] = {}
    sc.update(snapshot_id=s["snapshot_id"],entries=entries)
    status = "context_ready_analysis_pending" if partial else "ready"
    assert is_context_first(s) == partial
    e = b01(s, request_id="synthetic-partial" if partial else "synthetic-full", historical=historical,
            requested_utc="2026-12-10T14:27:55+00:00",completed_utc=CUT,latency_ms=5000)
    e["result"].update(report_scope="partial_independent_context" if partial else "full_analysis",
                       strategy_analysis="pending" if partial else "completed", runtime_status_at_completion=status,
                       readiness=dict(state="pending" if partial else "ready",not_ready=["strategy"] if partial else []))
    value = dict(status=status,bundle={"snapshot":s},display={"contextual_levels":sc,"warmup_snr":{}})
    if bad == "missing_window":
        del sc["readiness"]["previous_day"]["end_utc"]
    if bad == "missing_producer":
        del value["display"]["warmup_snr"]
    if bad == "wrong_contract":
        e["result"]["contract"]["contract_id"]="SYNTH:MNQ:2027-03"
    if bad == "disagreement":
        value["display"]["warmup_snr"]["5m"]=snr("5m",-2.0)
    report=report_from_publication(e,value,s["instrument"])
    report["historical"]=historical
    e["scenario_report"]=report
    return e

def cases():
    s=snapshot()
    for tf,v in zip(("1m","5m","15m","30m","1h","4h"),(-2.0,1.2500001,-1.25,0.0,2.0,-1.2500001)):
        s["timeframes"][tf]["snr"]=snr(tf,v)
    s["timeframes"]["4h"]["structure"]=ev("s4h","bos","bullish structure")
    s["timeframes"]["1h"]["structure"]=ev("s1h","bos","bullish structure")
    s["timeframes"]["15m"]["structure"]=ev("s15","choch","bearish CHoCH")
    alt=copy.deepcopy(s["preferred_scenario"])
    alt.update(id="synthetic:example:short",preference="alternative",direction="short",family="reversal",
               entry_zone=None,stop_loss=None,targets=[],risk_distance_points=None,state="WATCH")
    s["alternative_scenario"]=alt
    p=copy.deepcopy(s)
    p.update(preferred_scenario=None,alternative_scenario=None,setup_state="NO ANALYSIS",drawings=[],
             htf_context=None,alignment=None,observations=[],fair_value_gaps=None,draw_on_liquidity=None,
             warnings=[CONTEXT_FIRST_WARNING])
    for tf in p["timeframes"]:
        p["timeframes"][tf]["structure"]=None
    p["timeframes"]["4h"]["snr"]=copy.deepcopy(H["BASE"]["timeframes"]["4h"]["snr"])
    # Validate complete snapshots before intentionally corrupting envelope/sidecar cases.
    for name, snap in (("full", s), ("partial", p)):
        validate_snapshot(snap)
        for tf, frame in snap["timeframes"].items():
            validate_snr(frame["snr"], CUT)
        print(f"Canonical snapshot and all six SNR rows validated: {name}")
    out={"full":envelope(s),"partial":envelope(p,partial=True),"historical":envelope(p,partial=True,historical=True),
         "missing-window":envelope(s,bad="missing_window"),"disagreement":envelope(s,bad="disagreement"),
         "missing-producer":envelope(s,bad="missing_producer"),"wrong-contract":envelope(s,bad="wrong_contract")}
    for k in ("full","partial","historical","missing-window","disagreement"):
        rep=out[k]["scenario_report"]
        assert rep["status"]=="completed_as_of",(k,rep["reason"])
        assert rep["informational"] is True and rep["actionable"] is False
    assert out["partial"]["scenario_report"]["sections"]["scenarios"]==[]
    assert out["missing-window"]["scenario_report"]["sections"]["session_levels"]["slots"]["pdh"]["status"]=="UNAVAILABLE"
    assert out["disagreement"]["scenario_report"]["sections"]["signed_snr"]["rows"]["5m"]["status"]=="WITHHELD"
    assert out["missing-producer"]["scenario_report"]["reason"]=="producer_fields_missing:display.warmup_snr"
    assert out["wrong-contract"]["scenario_report"]["reason"]=="wrong_contract"
    out["mismatch"]=copy.deepcopy(out["full"])
    out["mismatch"]["result"]["sequence"]+=1
    out["actionable"]=copy.deepcopy(out["full"])
    out["actionable"]["scenario_report"]["actionable"]=True
    out["pending"]={"status":"pending","actionable":False,"scenario_report":None}
    out["failed"]={"status":"failed","actionable":False,"failure":"synthetic deadline elapsed","scenario_report":None}
    return out

if __name__=="__main__":
    first=cases()
    assert first==cases(),"Fixtures must be deterministic"
    Path(__file__).with_name("cases.generated.json").write_text(json.dumps(first,indent=2,allow_nan=False)+"\n",encoding="utf-8")
