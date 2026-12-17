"""Signed Live First SNR; independent of legacy unsigned src.snr.

Inputs are normalized MNQ candles, not a resampler or a feed-health classifier.
All output readings are validated against the shared wire contract.
"""
from __future__ import annotations

from collections import deque
from math import fsum

from src.live_contracts import (
    ContractError, SNR_VERSION, TIMEFRAMES, require, snr_direction, utc,
    validate_candle, validate_candle_series, validate_instrument, validate_snr,
)

PERIOD = 14
SLOPE_BARS = 3


def _empty(timeframe, availability, history):
    return {
        "timeframe": timeframe, "value": None, "direction": None,
        "slope": None, "change": None, "history": list(history),
        "candle_utc": None, "available_at_utc": None, "completed": None,
        "availability": availability, "calculation_version": SNR_VERSION,
    }


def _next_atr(atr, seed, tr):
    if atr is None:
        return fsum([*seed, tr]) / PERIOD if len(seed) == PERIOD - 1 else None
    alpha = 1.0 / PERIOD
    return alpha * tr + (1.0 - alpha) * atr


def _tr(bar, previous_close):
    high, low = bar["high"], bar["low"]
    if previous_close is None:
        return high - low  # ta.tr(true) on the first bar
    return max(high - low, abs(high - previous_close), abs(low - previous_close))


def calculate_signed_snr(candles, *, instrument, timeframe, as_of_utc,
                         provisional=None, known_closed_gaps=(), history_limit=100,
                         expected_completed_open_utc=None, momentum_start_utc=None):
    """Return separate completed and optional provisional wire readings.

    Only received data is visible at the explicit UTC cutoff. The caller supplies
    exact known-closed gap boundary pairs (previous close, next open); unknown
    gaps block subsequent calculation until backfilled/classified, not zero-filled.
    An optional expected completed open detects a missing trailing bar. No
    wall-clock inference of exchange sessions or freshness is made.
    An optional momentum_start_utc makes preceding bars ATR-only: no close
    lookback or prior SNR values from those bars enter momentum. Default
    behavior and the signed formula are unchanged.
    """
    validate_instrument(instrument)
    require(timeframe in TIMEFRAMES, "signed_snr", "unsupported timeframe")
    cutoff = utc(as_of_utc, "signed_snr.as_of")
    require(type(history_limit) is int and history_limit >= 0,
            "signed_snr", "history_limit must be a nonnegative integer")
    allowed = {(utc(a, "gap.start"), utc(b, "gap.end")) for a, b in known_closed_gaps}
    require(all(a < b for a, b in allowed), "signed_snr", "invalid closed gap")
    expected = (utc(expected_completed_open_utc, "signed_snr.expected")
                if expected_completed_open_utc is not None else None)
    momentum_start = (utc(momentum_start_utc, "signed_snr.momentum_start")
                      if momentum_start_utc is not None else None)
    visible = [b for b in candles if utc(b["received_at_utc"], "candle.received") <= cutoff]
    gaps = validate_candle_series(visible, instrument, timeframe, as_of_utc)
    unknown = {(utc(a, "gap.start"), utc(b, "gap.end")) for a, b in gaps} - allowed

    history = deque(maxlen=history_limit)
    closes = deque(maxlen=PERIOD)
    prior_values = deque(maxlen=SLOPE_BARS)
    seed = []
    atr = previous_close = previous_end = known = None
    current = _empty(timeframe, "missing", history)
    blocked = False

    def reading(bar, next_atr, effective_known):
        if len(closes) < PERIOD or next_atr is None:
            return _empty(timeframe, "warmup", history)
        if next_atr == 0:
            return _empty(timeframe, "zero_atr", history)
        value = (bar["close"] - closes[0]) / next_atr
        change = value - prior_values[-1] if prior_values and prior_values[-1] is not None else None
        slope = ((value - prior_values[0]) / SLOPE_BARS
                 if len(prior_values) == SLOPE_BARS and prior_values[0] is not None else None)
        return {
            **_empty(timeframe, "available", history),
            "value": value, "direction": snr_direction(value),
            "change": change, "slope": slope, "candle_utc": bar["open_utc"],
            "available_at_utc": effective_known.isoformat(), "completed": bar["completed"],
        }

    for bar in visible:
        start = utc(bar["open_utc"], "candle.open")
        if previous_end is not None and (previous_end, start) in unknown:
            current = _empty(timeframe, "missing", history)
            blocked = True
            break
        received = utc(bar["received_at_utc"], "candle.received")
        known = received if known is None else max(known, received)
        tr = _tr(bar, previous_close)
        atr = _next_atr(atr, seed, tr)
        if len(seed) < PERIOD:
            seed.append(tr)
        if momentum_start is None or start >= momentum_start:
            current = reading(bar, atr, known)
            if current["availability"] == "available":
                history.append({k: current[k] for k in ("candle_utc", "available_at_utc", "value")})
            current["history"] = list(history)
            prior_values.append(current["value"])
            closes.append(bar["close"])
        else:
            current = _empty(timeframe, "warmup", history)
        previous_close = bar["close"]
        previous_end = utc(bar["close_utc"], "candle.close")

    if expected is not None and (not visible or utc(visible[-1]["open_utc"], "candle.open") < expected):
        current = _empty(timeframe, "missing", history)
        blocked = True

    preview = None
    if provisional is not None and utc(provisional["received_at_utc"], "candle.received") <= cutoff:
        bar = validate_candle(provisional, instrument, as_of_utc)
        require(bar["timeframe"] == timeframe and not bar["completed"],
                "signed_snr", "expected provisional candle in same timeframe")
        start, end = (utc(bar[k], "candle.time") for k in ("open_utc", "close_utc"))
        # A superseded/expired provisional is not a substitute for a final bar.
        if cutoff < end:
            require(previous_end is None or start >= previous_end,
                    "signed_snr", "provisional overlaps completed history")
            if (momentum_start is not None and start < momentum_start) or blocked or (previous_end is not None and start > previous_end
                           and (previous_end, start) not in allowed):
                preview = _empty(timeframe, "missing", history)
            else:
                receipt = utc(bar["received_at_utc"], "candle.received")
                effective = receipt if known is None else max(known, receipt)
                preview = reading(bar, _next_atr(atr, seed, _tr(bar, previous_close)), effective)

    return {
        "completed": validate_snr(current, as_of_utc),
        "provisional": validate_snr(preview, as_of_utc) if preview is not None else None,
    }


def _alignment(readings):
    """Descriptive threshold agreement only; no strategy weights or trade rule."""
    directions = [r["direction"] for r in readings]
    bull, bear = directions.count("bullish"), directions.count("bearish")
    if bull and bear:
        return "mixed"
    if bull:
        return "aligned_bullish" if bull == len(directions) else "partial_bullish"
    if bear:
        return "aligned_bearish" if bear == len(directions) else "partial_bearish"
    if all(d == "neutral" for d in directions):
        return "neutral"
    return "unavailable" if all(d is None for d in directions) else "partial_neutral"


def build_multitimeframe_signed_snr(candles_by_timeframe, *, instrument, as_of_utc,
                                    provisional_by_timeframe=None, known_closed_gaps_by_timeframe=None,
                                    expected_completed_open_by_timeframe=None, history_limit=100,
                                    momentum_start_by_timeframe=None):
    """Independent six-frame readings; alignment uses completed values only."""
    provisional_by_timeframe = provisional_by_timeframe or {}
    known_closed_gaps_by_timeframe = known_closed_gaps_by_timeframe or {}
    expected_completed_open_by_timeframe = expected_completed_open_by_timeframe or {}
    momentum_start_by_timeframe = momentum_start_by_timeframe or {}
    for mapping in (candles_by_timeframe, provisional_by_timeframe,
                    known_closed_gaps_by_timeframe, expected_completed_open_by_timeframe,
                    momentum_start_by_timeframe):
        require(not (mapping.keys() - TIMEFRAMES.keys()), "signed_snr", "unsupported timeframe")
    completed, provisional = {}, {}
    for tf in TIMEFRAMES:
        result = calculate_signed_snr(
            candles_by_timeframe.get(tf, ()), instrument=instrument, timeframe=tf,
            as_of_utc=as_of_utc, provisional=provisional_by_timeframe.get(tf),
            known_closed_gaps=known_closed_gaps_by_timeframe.get(tf, ()),
            expected_completed_open_utc=expected_completed_open_by_timeframe.get(tf),
            history_limit=history_limit,
            momentum_start_utc=momentum_start_by_timeframe.get(tf),
        )
        completed[tf], provisional[tf] = result["completed"], result["provisional"]
    return {
        "completed": completed, "provisional": provisional,
        "alignment": _alignment(list(completed.values())),
        "ltf_alignment": _alignment([completed[t] for t in ("1m", "5m", "15m")]),
        "htf_alignment": _alignment([completed[t] for t in ("30m", "1h", "4h")]),
    }
