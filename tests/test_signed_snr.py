"""Synthetic-only acceptance tests for the independent signed indicator."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from src.live_contracts import ContractError, TIMEFRAMES, validate_snr, candle_close, session_bucket
from src.signed_snr import calculate_signed_snr, build_multitimeframe_signed_snr
from tests.fixtures.live_first.generate import candle, instrument, history, aggregate_complete

START = datetime(2026, 12, 10, 0, tzinfo=timezone.utc)
# 4h bars are CME session aligned: first bucket opens Mon 2026-12-07 18:00 ET.
START_4H = datetime(2026, 12, 7, 23, tzinfo=timezone.utc)


def opens(tf, n):
    if tf != "4h":
        return [START + timedelta(minutes=i * TIMEFRAMES[tf]) for i in range(n)]
    out, t = [], START_4H
    while len(out) < n:
        out.append(t)
        t = candle_close("4h", t)
        if session_bucket("4h", t) is None:  # 17:00 ET close: next bucket at 18:00
            t += timedelta(hours=1)
    return out


def bars(tf="1m", step=1, n=24):
    return [candle(t, 80000 + i * step, 80000 + (i + 1) * step, tf)
            for i, t in enumerate(opens(tf, n))]


def halts(rows):
    """Known closures between 4h session bars: exactly the 17:00-18:00 ET halt."""
    return [(a["close_utc"], b["open_utc"]) for a, b in zip(rows, rows[1:])
            if a["close_utc"] != b["open_utc"]
            and datetime.fromisoformat(b["open_utc"]) - datetime.fromisoformat(a["close_utc"]) == timedelta(hours=1)
            and session_bucket("4h", datetime.fromisoformat(a["close_utc"])) is None]


def calc(rows, tf="1m", **kw):
    cutoff = kw.pop("as_of_utc", rows[-1]["received_at_utc"] if rows else START.isoformat())
    if tf == "4h" and "known_closed_gaps" not in kw:
        kw["known_closed_gaps"] = halts(rows)
    return calculate_signed_snr(rows, instrument=instrument(), timeframe=tf,
                                as_of_utc=cutoff, **kw)


@pytest.mark.parametrize("tf", TIMEFRAMES)
@pytest.mark.parametrize("step, direction", [(1, "bullish"), (-1, "bearish"), (0, "neutral")])
def test_signed_constant_range(tf, step, direction):
    rows = bars(tf, step)
    result = calc(rows, tf)["completed"]
    assert result["value"] == pytest.approx(14 * step / (8 + abs(step)))
    assert result["direction"] == direction
    assert result["change"] == pytest.approx(0)
    assert result["slope"] == pytest.approx(0)
    assert len(result["history"]) == len(rows) - 14
    assert result == validate_snr(result, rows[-1]["received_at_utc"])


def test_seed_and_wilder_not_sma_with_price_gap():
    rows = bars(step=0, n=16)
    # First 14 TRs = 2 each; next TR = 10 (gap included), then TR = 2.
    for j in (14, 15):
        rows[j].update(open=20009, close=20009, high=20010, low=20008)
    assert calc(rows[:14])["completed"]["availability"] == "warmup"
    atr14 = (13 * 2 + 10) / 14
    atr15 = (13 * atr14 + 2) / 14
    first = calc(rows[:15])["completed"]
    second = calc(rows)["completed"]
    assert first["value"] == pytest.approx(9 / atr14)
    assert first["change"] is None and first["slope"] is None
    assert second["value"] == pytest.approx(9 / atr15)
    assert second["change"] == pytest.approx(9 / atr15 - 9 / atr14)
    assert second["slope"] is None


@pytest.mark.parametrize("delta, expected", [(2.5, "neutral"), (-2.5, "neutral"),
                                           (2.75, "bullish"), (-2.75, "bearish"),
                                           (2.25, "neutral"), (-2.25, "neutral")])
def test_strict_threshold(delta, expected):
    # All TRs exactly 2: move gradually within fixed per-bar 2-point ranges.
    rows = bars(step=0, n=15)
    for i, row in enumerate(rows):
        close = 20000 + (int(abs(delta) * 4 * i / 14) / 4) * (1 if delta > 0 else -1)
        row.update(open=close, close=close, high=close + 1, low=close - 1)
    result = calc(rows)["completed"]
    assert result["value"] == delta / 2
    assert result["direction"] == expected


def test_zero_atr_and_missing_are_null():
    rows = bars(step=0)
    for row in rows:
        row.update(high=row["close"], low=row["close"])
    r = calc(rows)["completed"]
    assert r["availability"] == "zero_atr"
    assert r["value"] is None and r["direction"] is None and r["history"] == []
    assert calc([])["completed"]["availability"] == "missing"


def test_prefix_and_late_receipt():
    rows = bars()
    cutoff = rows[18]["received_at_utc"]
    assert calc(rows, as_of_utc=cutoff) == calc(rows[:19])
    changed = deepcopy(rows)
    changed[-1].update(high=30000)
    assert calc(changed, as_of_utc=cutoff) == calc(rows[:19])
    late = deepcopy(rows)
    late[16]["received_at_utc"] = rows[20]["received_at_utc"]
    r = calc(late, as_of_utc=cutoff)["completed"]
    assert r["availability"] == "missing"
    restored = calc(late)["completed"]
    assert restored["value"] == pytest.approx(calc(rows)["completed"]["value"])
    sample = next(x for x in restored["history"] if x["candle_utc"] == late[16]["open_utc"])
    assert sample["available_at_utc"] == late[16]["received_at_utc"]


def test_gap_requires_explicit_classification_and_trailing_missing():
    rows = bars()
    missing = rows[:18] + rows[19:]
    r = calc(missing)["completed"]
    assert r["availability"] == "missing" and len(r["history"]) == 4
    pair = (rows[17]["close_utc"], rows[19]["open_utc"])
    assert calc(missing, known_closed_gaps=[pair])["completed"]["availability"] == "available"
    assert calc(rows[:-1], expected_completed_open_utc=rows[-1]["open_utc"])["completed"]["availability"] == "missing"


def test_provisional_isolated_and_expiry():
    rows = bars()
    start = datetime.fromisoformat(rows[-1]["close_utc"])
    p = candle(start, 80024, 79960, completed=False)
    cutoff = p["received_at_utc"]
    result = calc(rows, provisional=p, as_of_utc=cutoff)
    assert result["completed"] == calc(rows)["completed"]
    assert result["provisional"]["completed"] is False
    assert result["provisional"]["history"] == result["completed"]["history"]
    p2 = candle(start, 80024, 80120, completed=False)
    r2 = calc(rows, provisional=p2, as_of_utc=cutoff)
    assert r2["completed"] == result["completed"]
    assert r2["provisional"]["value"] != result["provisional"]["value"]
    assert calc(rows, provisional=p, as_of_utc=p["close_utc"])["provisional"] is None
    final = candle(start, 80024, 79960)
    closed = calc(rows + [final])["completed"]
    assert closed["completed"] is True
    assert closed["value"] == result["provisional"]["value"]
    assert len(closed["history"]) == len(result["completed"]["history"]) + 1


@pytest.mark.parametrize("kind", ["duplicate", "reordered", "wrong_contract", "wrong_symbol", "provisional"])
def test_invalid_inputs(kind):
    rows = bars()
    if kind == "duplicate":
        rows.insert(4, deepcopy(rows[3]))
    elif kind == "reordered":
        rows[4], rows[5] = rows[5], rows[4]
    elif kind == "wrong_contract":
        rows[4]["instrument"] = instrument("2027-03")
    elif kind == "wrong_symbol":
        rows[4]["instrument"]["symbol"] = "NQ"
    else:
        rows[4] = candle(START + timedelta(minutes=4), 80004, 80005, completed=False)
    with pytest.raises(ContractError):
        calc(rows)


def test_alignment_and_history_limit():
    inputs = {tf: bars(tf, step=-1) for tf in TIMEFRAMES}
    cutoff = inputs["4h"][-1]["close_utc"]
    gaps = {"4h": halts(inputs["4h"])}
    r = build_multitimeframe_signed_snr(inputs, instrument=instrument(), as_of_utc=cutoff, history_limit=2,
                                        known_closed_gaps_by_timeframe=gaps)
    assert r["alignment"] == r["ltf_alignment"] == r["htf_alignment"] == "aligned_bearish"
    assert all(len(x["history"]) == 2 for x in r["completed"].values())
    inputs["1m"] = bars(step=1)
    r = build_multitimeframe_signed_snr(inputs, instrument=instrument(), as_of_utc=cutoff,
                                        known_closed_gaps_by_timeframe=gaps)
    assert r["alignment"] == "mixed" and r["htf_alignment"] == "aligned_bearish"
    del inputs["1m"]
    r = build_multitimeframe_signed_snr(inputs, instrument=instrument(), as_of_utc=cutoff,
                                        known_closed_gaps_by_timeframe=gaps)
    assert r["alignment"] == "partial_bearish" and r["completed"]["1m"]["value"] is None


def test_real_fixture_generator_all_six_frames():
    minutes = history("bearish_continuation")
    inputs = {tf: aggregate_complete(minutes, tf) for tf in TIMEFRAMES}
    # Only for this fixture: generator intentionally excludes session closures
    # and incomplete UTC buckets; no inference for production feeds.
    gaps = {tf: [(a["close_utc"], b["open_utc"]) for a, b in zip(rows, rows[1:])
                 if a["close_utc"] != b["open_utc"]] for tf, rows in inputs.items()}
    cutoff = minutes[-1]["received_at_utc"]
    r = build_multitimeframe_signed_snr(inputs, instrument=instrument(), as_of_utc=cutoff,
                                        known_closed_gaps_by_timeframe=gaps)
    assert set(r["completed"]) == set(TIMEFRAMES)
    for tf, result in r["completed"].items():
        assert result["availability"] == "available", tf
        assert result["completed"] is True
        assert result["candle_utc"] == inputs[tf][-1]["open_utc"]
        assert validate_snr(result, cutoff) == result


@pytest.mark.parametrize("tf", TIMEFRAMES)
def test_variable_range_against_independent_exact_rational_oracle(tf):
    """Nonconstant range, gaps in price, both signs, slope and change; no engine ATR helper."""
    from fractions import Fraction
    rows=bars(tf,n=24)
    for i,row in enumerate(rows):
        op=20000+((i*7)%23-i*2)/4
        close=20000+((i*i)%33-i*3)/4
        row.update(open=op,close=close,high=max(op,close)+(1+i%4)/4,
                   low=min(op,close)-(1+i%3)/4)
    q=lambda x: Fraction(str(x))
    ranges=[]
    for i,row in enumerate(rows):
        h,l=q(row["high"]),q(row["low"])
        ranges.append(h-l if i==0 else max(h-l,abs(h-q(rows[i-1]["close"])),
                                           abs(l-q(rows[i-1]["close"]))))
    atr=sum(ranges[:14])/14
    expected=[]
    for i in range(14,len(rows)):
        atr=(13*atr+ranges[i])/14
        expected.append((q(rows[i]["close"])-q(rows[i-14]["close"]))/atr)
    actual=calc(rows,tf)["completed"]
    assert actual["value"]==pytest.approx(float(expected[-1]),abs=1e-12)
    assert actual["change"]==pytest.approx(float(expected[-1]-expected[-2]),abs=1e-12)
    assert actual["slope"]==pytest.approx(float((expected[-1]-expected[-4])/3),abs=1e-12)
    assert [x["value"] for x in actual["history"]]==pytest.approx([float(v) for v in expected],abs=1e-12)
    direction="bullish" if expected[-1]>Fraction(5,4) else "bearish" if expected[-1]<-Fraction(5,4) else "neutral"
    assert actual["direction"]==direction
