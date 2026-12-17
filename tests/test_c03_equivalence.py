"""C03 equivalence fixtures: production signed SNR and aggregation vs slow reference.

Synthetic data only. Production code is imported, never modified. Any later
runtime optimization (incremental aggregation, retained ATR state, ...) must keep
every test here passing. Numeric tolerance 1e-9 per the C03 spec section 14;
directions, availability, ordering and bucket membership must match exactly.
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from src.live_contracts import TIMEFRAMES, snr_direction
from src.live_first_runtime import aggregate
from src.signed_snr import build_multitimeframe_signed_snr, calculate_signed_snr
from tests.fixtures.live_first.generate import instrument
from tests.reference.reference_indicators import (
    IncrementalSignedSNR, aggregate_ref, final_reading, session_bucket_ref, signed_snr_series,
)

UTC = timezone.utc
ET = ZoneInfo("America/New_York")
TOL = 1e-9
INST = instrument()


def iso(t):
    return t.astimezone(UTC).isoformat()


def bar(start, o, h, l, c, tf="1m", minutes=1, volume=100):
    """Completed candle; prices in ticks (0.25)."""
    end = start + timedelta(minutes=minutes)
    return {"instrument": dict(INST), "timeframe": tf, "open_utc": iso(start), "close_utc": iso(end),
            "available_at_utc": iso(end), "received_at_utc": iso(end), "completed": True,
            "open": o / 4, "high": h / 4, "low": l / 4, "close": c / 4, "volume": volume}


def walk(starts, seed, base=80000, tf="1m", minutes=1):
    rng = random.Random(seed)
    out, close = [], base
    for t in starts:
        o = close
        c = o + rng.randint(-12, 12)
        h = max(o, c) + rng.randint(0, 6)
        l = min(o, c) - rng.randint(0, 6)
        out.append(bar(t, o, h, l, c, tf, minutes, volume=rng.randint(1, 500)))
        close = c
    return out


def gaps_of(rows):
    return [(a["close_utc"], b["open_utc"]) for a, b in zip(rows, rows[1:])
            if a["close_utc"] != b["open_utc"]]


def session_minutes(*session_dates):
    """All 1m opens of the given ET session-open dates (18:00 ET to 17:00 next day)."""
    out = []
    for d in session_dates:
        t = datetime(d.year, d.month, d.day, 18, tzinfo=ET).astimezone(UTC)
        out += [t + timedelta(minutes=i) for i in range(23 * 60)]
    return out


def prod(rows, tf="1m", gaps=(), **kw):
    cutoff = kw.pop("as_of_utc", rows[-1]["received_at_utc"])
    return calculate_signed_snr(rows, instrument=INST, timeframe=tf, as_of_utc=cutoff,
                                known_closed_gaps=gaps, **kw)["completed"]


def assert_same(p, r, ctx=""):
    assert p["availability"] == r["availability"], ctx
    assert p["direction"] == r["direction"], ctx
    if r["value"] is None:
        assert p["value"] is None, ctx
    else:
        assert p["value"] == pytest.approx(r["value"], abs=TOL), ctx
    for k in ("change", "slope"):
        if k in r:
            assert (p[k] is None) == (r[k] is None), (ctx, k)
            if r[k] is not None:
                assert p[k] == pytest.approx(r[k], abs=TOL), (ctx, k)


def assert_history(p, r):
    ph = p["history"]
    rh = r["history"][-len(ph):] if ph else []
    assert [h["candle_utc"] for h in ph] == [h["candle_utc"] for h in rh]
    for a, b in zip(ph, rh):
        assert a["value"] == pytest.approx(b["value"], abs=TOL)


MINUTE_STARTS = [datetime(2026, 12, 10, 15, tzinfo=UTC) + timedelta(minutes=i) for i in range(240)]


# ------------------------------------------------------------------ signed SNR

@pytest.mark.parametrize("seed", [1, 2, 3, 7, 11])
@pytest.mark.parametrize("n", [13, 14, 15, 16, 17, 18, 60, 240])
def test_signed_snr_matches_reference(seed, n):
    rows = walk(MINUTE_STARTS[:n], seed)
    p, r = prod(rows), final_reading(rows)
    assert_same(p, r, (seed, n))
    assert_history(p, r)


def test_warmup_boundaries_15_16_18():
    rows = walk(MINUTE_STARTS[:18], 5)
    series, _ = signed_snr_series(rows)
    assert [s["availability"] for s in series][:15] == ["warmup"] * 14 + ["available"]
    assert series[14]["change"] is None and series[15]["change"] is not None
    assert series[16]["slope"] is None and series[17]["slope"] is not None
    for k in (14, 15, 16, 17, 18):
        assert_same(prod(rows[:k]), final_reading(rows[:k]), k)


def test_zero_atr_matches():
    rows = [bar(t, 80000, 80000, 80000, 80000) for t in MINUTE_STARTS[:20]]
    p, r = prod(rows), final_reading(rows)
    assert r["availability"] == "zero_atr"
    assert_same(p, r)


def _threshold_rows(sign, scale=1):
    """Constant 2.0-point range, close moves +-2.5 points over the 14-bar lookback."""
    closes = [80000 + sign * scale * max(0, i - 4) for i in range(15)]
    return [bar(t, c, c + 4, c - 4, c) for t, c in zip(MINUTE_STARTS, closes)]


@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize("scale", [1, 2])
def test_threshold_series_match(sign, scale):
    rows = _threshold_rows(sign, scale)
    p, r = prod(rows), final_reading(rows)
    assert_same(p, r, (sign, scale))
    # exact float equality, not just tolerance, for the decisive value
    assert p["value"] == r["value"]
    if scale == 1:  # exactly on the threshold: equality is neutral
        assert p["value"] == sign * 1.25 and p["direction"] == "neutral"


@pytest.mark.parametrize("value, expected", [
    (1.25, "neutral"), (-1.25, "neutral"), (0.0, "neutral"),
    (math.nextafter(1.25, 2), "bullish"), (math.nextafter(-1.25, -2), "bearish"),
    (math.nextafter(1.25, 0), "neutral"), (math.nextafter(-1.25, 0), "neutral"),
    (1.2500000001, "bullish"), (-1.2500000001, "bearish"),
])
def test_threshold_direction_exact(value, expected):
    from tests.reference.reference_indicators import direction
    assert snr_direction(value) == expected
    assert direction(value) == expected


def test_approved_gap_continues_and_unknown_gap_blocks():
    starts = MINUTE_STARTS[:20] + MINUTE_STARTS[30:60]
    rows = walk(starts, 9)
    gaps = gaps_of(rows)
    assert len(gaps) == 1
    p, r = prod(rows, gaps=gaps), final_reading(rows, gaps)
    assert r["availability"] == "available"
    assert_same(p, r)
    assert_history(p, r)
    p2, r2 = prod(rows), final_reading(rows)
    assert r2["availability"] == "missing"
    assert p2["availability"] == "missing" and p2["value"] is None


# ------------------------------------------------ incremental vs batch / order

def test_incremental_bar_by_bar_equals_batch():
    rows = walk(MINUTE_STARTS[:80], 21)
    inc = IncrementalSignedSNR()
    full_p = prod(rows)
    outs = []
    for k, b in enumerate(rows, start=1):
        r = inc.push(b)
        p_prefix = prod(rows[:k])
        # visibility cutoff on the full list must equal the prefix computation
        p_cut = prod(rows, as_of_utc=rows[k - 1]["received_at_utc"])
        assert_same(p_prefix, r, k)
        assert p_cut == p_prefix
        if r["availability"] == "available":
            outs.append((r["candle_utc"], r["value"]))
    # batch history equals the ordered sequence of incremental results (tail limit 100)
    assert [(h["candle_utc"], pytest.approx(h["value"], abs=TOL)) for h in full_p["history"]] == outs[-100:]


def test_history_order_is_strictly_chronological():
    rows = walk(MINUTE_STARTS, 33)
    hist = prod(rows)["history"]
    times = [h["candle_utc"] for h in hist]
    assert times == sorted(times) and len(set(times)) == len(times)
    assert times == [r["candle_utc"] for r in signed_snr_series(rows)[0]
                     if r["availability"] == "available"][-100:]


# ---------------------------------------------------------------- aggregation

# Thu 2026-10-29 EDT session, then Sun 2026-11-01 EST session (DST ends Nov 1).
DST_SESSIONS = (datetime(2026, 10, 29).date(), datetime(2026, 11, 1).date())


def _agg(rows):
    approved = gaps_of(rows)
    return aggregate(rows, None, INST, rows[-1]["received_at_utc"], approved)


@pytest.fixture(scope="module")
def dst_rows():
    return walk(session_minutes(*DST_SESSIONS), 77)


@pytest.fixture(scope="module")
def dst_agg(dst_rows):
    return _agg(dst_rows)


def test_session_bucket_reference_matches_production():
    from src.live_contracts import session_bucket
    for t in session_minutes(*DST_SESSIONS)[::7] + [
            datetime(2026, 10, 30, 21, 0, tzinfo=UTC), datetime(2026, 10, 30, 21, 59, tzinfo=UTC),
            datetime(2026, 11, 1, 22, 59, tzinfo=UTC), datetime(2026, 11, 1, 23, 0, tzinfo=UTC),
            datetime(2026, 3, 8, 22, 0, tzinfo=UTC), datetime(2026, 3, 8, 23, 0, tzinfo=UTC)]:
        for tf in TIMEFRAMES:
            assert session_bucket(tf, t) == session_bucket_ref(tf, t), (tf, t)


def test_4h_session_alignment_across_dst(dst_agg):
    completed, _, _ = dst_agg
    opens = [datetime.fromisoformat(c["open_utc"]).astimezone(ET).strftime("%m-%d %H:%M")
             for c in completed["4h"]]
    assert opens == ["10-29 18:00", "10-29 22:00", "10-30 02:00", "10-30 06:00", "10-30 10:00",
                     "10-30 14:00", "11-01 18:00", "11-01 22:00", "11-02 02:00", "11-02 06:00",
                     "11-02 10:00", "11-02 14:00"]
    last = completed["4h"][5]
    assert (datetime.fromisoformat(last["close_utc"]) - datetime.fromisoformat(last["open_utc"])) == timedelta(hours=3)


@pytest.mark.parametrize("tf", [tf for tf in TIMEFRAMES if tf != "1m"])
def test_aggregation_matches_reference(dst_rows, dst_agg, tf):
    completed, _, _ = dst_agg
    ref = aggregate_ref(dst_rows, tf)
    assert len(completed[tf]) == len(ref)
    for p, r in zip(completed[tf], ref):
        assert datetime.fromisoformat(p["open_utc"]) == r["open_utc"]
        assert datetime.fromisoformat(p["close_utc"]) == r["close_utc"]
        assert (p["open"], p["high"], p["low"], p["close"], p["volume"]) == \
            (r["open"], r["high"], r["low"], r["close"], r["volume"])
        assert datetime.fromisoformat(p["received_at_utc"]) == r["received"]
    opens = [p["open_utc"] for p in completed[tf]]
    assert opens == sorted(opens)


def test_aggregation_with_intrasession_hole():
    starts = session_minutes(DST_SESSIONS[1])
    starts = starts[:300] + starts[307:]  # 7 minutes missing at 23:00 ET
    rows = walk(starts, 5)
    completed, _, closures = _agg(rows)
    for tf in TIMEFRAMES:
        if tf == "1m":
            continue
        ref = aggregate_ref(rows, tf)
        assert [c["open_utc"] for c in completed[tf]] == [iso(r["open_utc"]) for r in ref], tf
        assert closures[tf], tf  # the hole leaves an approved higher-TF gap
    with pytest.raises(ValueError, match="unclassified_base_gap"):
        aggregate(rows, None, INST, rows[-1]["received_at_utc"], [])


@pytest.mark.parametrize("tf", list(TIMEFRAMES))
def test_snr_on_aggregated_frames(dst_agg, tf):
    completed, _, closures = dst_agg
    frame = completed[tf]
    p = prod(frame, tf, gaps=closures[tf])
    r = final_reading(frame, closures[tf])
    assert_same(p, r, tf)
    assert_history(p, r)


def test_multitimeframe_matches_per_frame_and_order(dst_agg):
    completed, _, closures = dst_agg
    cutoff = completed["1m"][-1]["received_at_utc"]
    out = build_multitimeframe_signed_snr(completed, instrument=INST, as_of_utc=cutoff,
                                          known_closed_gaps_by_timeframe=closures)
    assert list(out["completed"]) == list(TIMEFRAMES)
    for tf in TIMEFRAMES:
        assert_same(out["completed"][tf], final_reading(completed[tf], closures[tf]), tf)
