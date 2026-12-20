"""Causal session extrema for explicit MNQ synthetic minute bars.

Session boundaries are from config/sessions.yaml. No real-feed admission or
structural-level certification is performed by this module.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
WINDOWS = {
    "london": (time(2), time(5)),
    "overnight": (time(18), time(9, 30)),
    "premarket": (time(4), time(9, 30)),
}


def _parse(timestamp):
    dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Timezone-aware UTC candle times required")
    return dt.astimezone(timezone.utc)


def _bounds(session, as_of):
    et = as_of.astimezone(ET)
    d = et.date()
    if session == "previous_day":
        # Previous completed cash session, skipping weekends.
        day = d - timedelta(days=1)
        while day.weekday() >= 5:
            day -= timedelta(days=1)
        return (
            datetime.combine(day, time(9, 30), ET).astimezone(timezone.utc),
            datetime.combine(day, time(16), ET).astimezone(timezone.utc),
        )
    start, end = WINDOWS[session]
    # Overnight starts on the preceding calendar date before the 09:30 close.
    start_day = d - timedelta(days=1) if session == "overnight" and et.time() < end else d
    if session == "overnight" and et.time() >= time(18):
        start_day = d
    if session == "overnight" and end <= et.time() < time(18):
        start_day = d - timedelta(days=1)
    start_dt = datetime.combine(start_day, start, ET)
    end_day = start_day + timedelta(days=1) if start > end else start_day
    end_dt = datetime.combine(end_day, end, ET)
    return start_dt.astimezone(timezone.utc), end_dt.astimezone(timezone.utc)


def calculate_session_levels(bars, as_of, contract="SYNTH:MNQ:DEMO"):
    """Require one complete minute per eligible window; never use future bars."""
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware")
    as_of = as_of.astimezone(timezone.utc)
    points = {}
    for bar in bars:
        stamp = _parse(bar["time"])
        if stamp >= as_of:
            continue
        if stamp.second or stamp.microsecond:
            raise ValueError("Expected aligned one-minute candles")
        if stamp in points:
            raise ValueError("Duplicate candle timestamp")
        if bar.get("contract", contract) != contract:
            raise ValueError("Contract mismatch")
        if not (bar["low"] <= bar["open"] <= bar["high"] and
                bar["low"] <= bar["close"] <= bar["high"]):
            raise ValueError("Invalid OHLC")
        points[stamp] = bar

    levels = []
    for session, prefix in (("previous_day", "PD"), ("london", "LO"),
                            ("overnight", "ON"), ("premarket", "PM")):
        start, end = _bounds(session, as_of)
        # For previous-day current morning: only publish completed cash session.
        cutoff = min(as_of, end)
        if cutoff <= start:
            status, window = "unavailable", []
        else:
            expected = int((cutoff - start).total_seconds() // 60)
            window = [points.get(start + timedelta(minutes=i)) for i in range(expected)]
            complete = all(x is not None for x in window) and len(window) == expected
            status = ("completed" if as_of >= end else "developing") if complete else "unavailable"
        for suffix, field in (("H", "high"), ("L", "low")):
            price = (max(x[field] for x in window) if suffix == "H"
                     else min(x[field] for x in window)) if window and status != "unavailable" else None
            levels.append({
                "label": prefix + suffix, "kind": session.replace("_", " ") + " " + field,
                "price": price, "status": status,
                "available": status != "unavailable", "contract": contract,
                "window_start": start.isoformat(), "window_end": end.isoformat(),
            })
    return levels
