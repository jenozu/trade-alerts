from copy import deepcopy
from datetime import datetime, timedelta
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

from src.independent_chart_levels import calculate_chart_levels
from src.live_contracts import ContractError, validate_drawing, stable_drawing_id

ROOT = Path(__file__).resolve().parents[1]
CONFIG = yaml.safe_load((ROOT / "config/sessions.yaml").read_text())
READY = json.loads((ROOT / "tests/fixtures/live_first/ready.json").read_text())
INST = READY["instrument"]
ET = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")
STEP = timedelta(minutes=1)


def et(value):
    return datetime.fromisoformat(value).replace(tzinfo=ET).astimezone(UTC)


def bar(t, high=20100, low=20000, delay=0):
    end = t + STEP
    return dict(instrument=deepcopy(INST), timeframe="1m", open_utc=t.isoformat(),
                close_utc=end.isoformat(), available_at_utc=end.isoformat(),
                received_at_utc=(end+timedelta(seconds=delay)).isoformat(),
                completed=True, open=20050, high=high, low=low, close=20050, volume=0)


def minutes(start, end, **kwargs):
    a,b = et(start),et(end)
    return [bar(a+i*STEP, **kwargs) for i in range(int((b-a)/STEP))]


def fresh(cutoff, bars):
    now = et(cutoff)
    known = [b for b in bars if b["completed"] and datetime.fromisoformat(b["received_at_utc"]) <= now]
    receipt = max(datetime.fromisoformat(b["received_at_utc"]) for b in known)
    close = max(datetime.fromisoformat(b["close_utc"]) for b in known)
    return dict(connection="connected", freshness="fresh", last_received_utc=receipt.isoformat(),
                age_seconds=(now-receipt).total_seconds(),
                completed_age_seconds=(now-close).total_seconds(), max_completed_age_seconds=90,
                reason=None, warnings=[])


def run(bars, cutoff, **kw):
    return calculate_chart_levels(bars, instrument=INST,
        session_id=kw.pop("session_id", "test-session"), as_of_utc=et(cutoff).isoformat(),
        sessions_config=CONFIG, **kw)


def values(result):
    return {x["label"]: (x["zone"]["lower"], x["status"]) for x in result["levels"]}


def test_independent_ranges_and_boundary_extrema():
    prior = minutes("2026-12-11T09:30","2026-12-11T16:00",high=20200,low=19900)
    overnight = minutes("2026-12-13T18:00","2026-12-14T09:30")
    overnight[0]["high"] = 20300
    london_start = int((et("2026-12-14T02:00")-et("2026-12-13T18:00"))/STEP)
    overnight[london_start]["low"] = 19800
    overnight[-1]["high"] = 20400
    after = bar(et("2026-12-14T09:30"),high=21000,low=19000)
    bars = prior+overnight+[after]
    r = run(bars,"2026-12-14T09:30",feed=fresh("2026-12-14T09:30",bars))
    assert r["previous_rth_date"] == "2026-12-11"
    assert values(r) == {"pdh":(20200,"final"),"pdl":(19900,"final"),
        "london_high":(20100,"final"),"london_low":(19800,"final"),
        "overnight_high":(20400,"final"),"overnight_low":(19800,"final"),
        "pmh":(20400,"final"),"pml":(20000,"final")}
    assert len(r["drawings"]) == 8 and all(d["status"]=="active" for d in r["drawings"])
    assert r["liquidity"] is None and r["support_resistance"] is None
    for d in r["drawings"]:
        assert validate_drawing(d, INST, r["as_of_utc"]) == d
    assert run(list(reversed(bars)),"2026-12-14T09:30",
               feed=fresh("2026-12-14T09:30",bars)) == r


def test_london_available_without_overnight_prior_or_htf():
    bars = minutes("2026-12-14T02:00","2026-12-14T05:00")
    result = run(bars,"2026-12-14T05:00",feed=fresh("2026-12-14T05:00",bars))
    assert values(result)["london_high"] == (20100,"final")
    assert result["readiness"]["overnight"]["reason"] == "missing_completed_minutes"
    assert result["readiness"]["previous_day"]["missing_minutes"] == 390
    assert result["readiness"]["premarket"]["status"] == "developing"


def test_developing_final_same_ids_and_no_lookahead():
    bars = minutes("2026-12-14T02:00","2026-12-14T05:00")
    bars[-1]["high"]=20500
    a=run(bars,"2026-12-14T04:59")
    b=run(bars,"2026-12-14T05:00")
    assert values(a)["london_high"]==(20100,"developing")
    assert values(b)["london_high"]==(20500,"final")
    assert next(d["id"] for d in a["drawings"] if d["label"]=="london_high") == next(
        d["id"] for d in b["drawings"] if d["label"]=="london_high")
    assert a==run(bars[:-1],"2026-12-14T04:59")


def test_late_receipt_and_provisional_do_not_fill_gap():
    bars=minutes("2026-12-14T02:00","2026-12-14T05:00")
    bars[-1]=bar(et("2026-12-14T04:59"),high=20500,delay=10)
    p=deepcopy(bars[-1])
    p.update(completed=False, available_at_utc=et("2026-12-14T04:59:30").isoformat(),
             received_at_utc=et("2026-12-14T04:59:30").isoformat(),high=22000)
    a=run(bars+[p],"2026-12-14T05:00")
    assert a["readiness"]["london"]["missing_minutes"]==1
    assert "london_high" not in values(a)
    b=run(bars+[p],"2026-12-14T05:00:10")
    assert values(b)["london_high"]==(20500,"final")
    assert b["readiness"]["london"]["known_at_utc"]==et("2026-12-14T05:00:10").isoformat()


@pytest.mark.parametrize("date,expected", [("2026-03-06","07:00"),("2026-03-09","06:00"),
    ("2026-03-23","06:00"),("2026-10-26","06:00"),("2026-11-02","07:00")])
def test_london_fixed_et_across_dst(date,expected):
    result=run(minutes(date+"T02:00",date+"T05:00"),date+"T05:00")
    assert result["readiness"]["london"]["start_utc"]==date+"T"+expected+":00+00:00"
    assert result["readiness"]["london"]["expected_minutes"]==180


def test_no_silent_previous_day_fallback_and_explicit_holiday():
    friday=minutes("2026-12-11T09:30","2026-12-11T16:00")
    r=run(friday,"2026-12-15T05:00")
    assert r["previous_rth_date"]=="2026-12-14" and "pdh" not in values(r)
    closure=(et("2026-12-14T09:30").isoformat(),et("2026-12-14T16:00").isoformat())
    r=run(friday,"2026-12-15T05:00",approved_closures=[closure])
    assert r["previous_rth_date"]=="2026-12-11" and "pdh" in values(r)


def test_partial_closure_unavailable():
    bars=minutes("2026-12-14T02:00","2026-12-14T05:00")
    closure=(et("2026-12-14T03:00").isoformat(),et("2026-12-14T03:30").isoformat())
    r=run(bars,"2026-12-14T05:00",approved_closures=[closure])
    assert r["readiness"]["london"]["reason"]=="approved_closure_intersects_window"


def test_stale_and_no_feed_keep_levels_but_no_active_drawings():
    bars=minutes("2026-12-14T02:00","2026-12-14T05:00")
    f=fresh("2026-12-14T05:03",bars)
    for feed in (None,f,dict(f,freshness="stale")):
        r=run(bars,"2026-12-14T05:03",feed=feed)
        assert not r["fresh"] and values(r)["london_high"]==(20100,"final")
        assert all(d["status"]=="stale" for d in r["drawings"])


def test_duplicate_mixed_contract_and_off_grid_rejected():
    b=bar(et("2026-12-14T04:59"))
    with pytest.raises(ContractError):
        run([b,b],"2026-12-14T05:00")
    other=deepcopy(b)
    other["instrument"]["contract_id"]="SYNTH:MNQ:2027-03"
    with pytest.raises(ContractError):
        run([other],"2026-12-14T05:00")
    with pytest.raises(ContractError):
        run([dict(b,high=20100.1)],"2026-12-14T05:00")


def test_previous_day_available_at_rollover_and_not_weekend():
    bars=minutes("2026-12-11T09:30","2026-12-11T16:00")
    assert not values(run(bars,"2026-12-12T10:00"))
    r=run(bars,"2026-12-13T18:00")
    assert values(r)["pdh"]==(20100,"final")
    assert next(x["available_at_utc"] for x in r["levels"] if x["label"]=="pdh")==et("2026-12-13T18:00").isoformat()


def test_canonical_existing_selection_without_new_ranking():
    s=deepcopy(READY)
    cutoff="2026-12-10T09:28"
    bars=[s["last_completed_candle"]]
    r=run(bars,cutoff,session_id=s["session_id"],feed=s["feed"],
          validated_context=s,selected_ids={"liquidity":["swing_high"]})
    assert r["liquidity"]==s["liquidity"] and r["support_resistance"] is None
    d=next(d for d in r["drawings"] if d["label"]=="Example swing high")
    assert d["id"]==stable_drawing_id(INST,s["session_id"],"swing_high","horizontal_line")
    assert run(bars,"2026-12-10T09:29",session_id=s["session_id"],
               validated_context=s,selected_ids={"liquidity":["swing_high"]})["liquidity"] is None
    with pytest.raises(ContractError):
        run(bars,cutoff,session_id=s["session_id"],validated_context=s,
            selected_ids={"liquidity":["unknown"]})
