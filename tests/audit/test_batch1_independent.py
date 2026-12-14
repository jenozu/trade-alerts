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
