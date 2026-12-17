"""C03 slow, obviously correct reference indicators. TEST-ONLY; never imported by src.

Written from the conventions in src/signed_snr.py and src/live_contracts.py at
43d30e93 without importing their algorithms, so that any later optimization of the
production path can be checked against an independent oracle:

* True range: the very first bar uses high - low (ta.tr(true)); later bars use
  max(high - low, |high - prev_close|, |low - prev_close|). The previous close is
  carried across approved (known-closed) gaps.
* Wilder ATR(14): the first value is the simple mean of the first 14 true ranges
  (math.fsum / 14, available on the 14th bar, index 13); afterwards
  atr = (1/14) * tr + (1 - 1/14) * atr_prev. The operation order matches the
  production recurrence so results are bit-comparable, not merely close.
* Signed SNR on bar i (i >= 14): (close[i] - close[i-14]) / ATR14[i]. First value
  needs 15 completed bars. ATR == 0 gives no value ("zero_atr").
* change = value - previous value; slope = (value - value three bars earlier) / 3;
  either is None if the referenced value does not exist.
* Direction: strictly > +1.25 bullish, strictly < -1.25 bearish, otherwise
  neutral (equality is neutral).
* An unknown (unapproved) gap between consecutive bars stops the calculation; the
  result is "missing".
* Session 4h: CME Globex session opens 18:00 America/New_York and closes 17:00 the
  next day. 4h buckets open at 18, 22, 02, 06, 10, 14 ET; the last bucket is
  shortened to 14:00-17:00. Minutes in the 17:00-18:00 halt belong to no bucket.
  1m..1h buckets are plain UTC floor buckets. Only complete buckets (every minute
  present, in order) are emitted.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

PERIOD = 14
THRESHOLD = 1.25
ET = ZoneInfo("America/New_York")
UTC = timezone.utc
MINUTES = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240}


def parse(ts):
    return datetime.fromisoformat(ts)


def direction(value):
    if value is None:
        return None
    if value > THRESHOLD:
        return "bullish"
    if value < -THRESHOLD:
        return "bearish"
    return "neutral"


def true_ranges(bars):
    out = []
    for i, b in enumerate(bars):
        if i == 0:
            out.append(b["high"] - b["low"])
        else:
            pc = bars[i - 1]["close"]
            out.append(max(b["high"] - b["low"], abs(b["high"] - pc), abs(b["low"] - pc)))
    return out


def wilder_atr(bars):
    """List of ATR14 per bar (None during the 13-bar warmup)."""
    trs = true_ranges(bars)
    out = []
    atr = None
    for i, tr in enumerate(trs):
        if i < PERIOD - 1:
            out.append(None)
            continue
        if i == PERIOD - 1:
            atr = math.fsum(trs[:PERIOD]) / PERIOD
        else:
            alpha = 1.0 / PERIOD
            atr = alpha * tr + (1.0 - alpha) * atr
        out.append(atr)
    return out


def signed_snr_series(bars, approved_gaps=()):
    """Per-bar readings for a completed series, evaluated slowly from scratch.

    Returns a list of dicts {candle_utc, value, direction, change, slope,
    availability}; stops (and appends nothing further) at the first unknown gap.
    The second return value is True when an unknown gap blocked the series.
    """
    allowed = {(parse(a), parse(b)) for a, b in approved_gaps}
    usable = []
    blocked = False
    for b in bars:
        if usable:
            prev_end, start = parse(usable[-1]["close_utc"]), parse(b["open_utc"])
            if start > prev_end and (prev_end, start) not in allowed:
                blocked = True
                break
        usable.append(b)
    atrs = wilder_atr(usable)
    values = []
    out = []
    for i, b in enumerate(usable):
        atr = atrs[i]
        if i < PERIOD or atr is None:
            value, avail = None, "warmup"
        elif atr == 0:
            value, avail = None, "zero_atr"
        else:
            value, avail = (b["close"] - usable[i - PERIOD]["close"]) / atr, "available"
        prev = values[-1] if values else None
        three = values[-3] if len(values) >= 3 else None
        out.append({
            "candle_utc": b["open_utc"], "value": value, "direction": direction(value),
            "change": (value - prev) if value is not None and prev is not None else None,
            "slope": ((value - three) / 3) if value is not None and three is not None else None,
            "availability": avail,
        })
        values.append(value)
    return out, blocked


def final_reading(bars, approved_gaps=()):
    series, blocked = signed_snr_series(bars, approved_gaps)
    if blocked or not series:
        return {"value": None, "direction": None, "availability": "missing",
                "history": [r for r in series if r["availability"] == "available"]}
    last = dict(series[-1])
    last["history"] = [r for r in series if r["availability"] == "available"]
    return last


# ---------------------------------------------------------------- aggregation

def session_bucket_ref(tf, t):
    """(open, close) UTC or None (halt). Independent of src.live_contracts."""
    n = MINUTES[tf]
    if tf != "4h":
        epoch = int(t.timestamp())
        start = datetime.fromtimestamp(epoch - epoch % (n * 60), UTC)
        return start, start + timedelta(minutes=n)
    local = t.astimezone(ET).replace(tzinfo=None)
    day = local.date() if local.hour >= 18 else local.date() - timedelta(days=1)
    opened = datetime(day.year, day.month, day.day, 18)
    minutes = (local - opened).total_seconds() / 60
    if minutes >= 23 * 60:
        return None
    k = int(minutes // 240)
    lo = opened + timedelta(minutes=240 * k)
    hi = opened + timedelta(minutes=min(240 * (k + 1), 23 * 60))
    return (lo.replace(tzinfo=ET).astimezone(UTC), hi.replace(tzinfo=ET).astimezone(UTC))


def aggregate_ref(rows, tf):
    """Complete buckets only, chronological, as (open_utc, close_utc, o, h, l, c, volume, received)."""
    groups = {}
    order = []
    for r in rows:
        key = session_bucket_ref(tf, parse(r["open_utc"]))
        if key is None:
            continue
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(r)
    out = []
    for key in sorted(order):
        start, end = key
        group = groups[key]
        size = int((end - start).total_seconds() // 60)
        if len(group) != size:
            continue
        if any(parse(c["open_utc"]) != start + timedelta(minutes=i) for i, c in enumerate(group)):
            continue
        vols = [c["volume"] for c in group]
        out.append({
            "open_utc": start, "close_utc": end, "open": group[0]["open"],
            "high": max(c["high"] for c in group), "low": min(c["low"] for c in group),
            "close": group[-1]["close"],
            "volume": None if any(v is None for v in vols) else sum(vols),
            "received": max(parse(c["received_at_utc"]) for c in group),
        })
    return out


class IncrementalSignedSNR:
    """Bar-by-bar reference: recomputes from the full retained prefix every step.

    Deliberately O(N^2): its only job is to agree with the batch reference.
    """

    def __init__(self, approved_gaps=()):
        self.bars = []
        self.approved = tuple(approved_gaps)

    def push(self, bar):
        self.bars.append(bar)
        return final_reading(self.bars, self.approved)
