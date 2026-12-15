"""Independent chart context: no strategy, aggregation or runtime dependencies."""
from datetime import datetime, timedelta, time, timezone
from copy import deepcopy
from zoneinfo import ZoneInfo

from src.live_contracts import (
    ContractError, utc, validate_instrument, validate_candle, validate_feed,
    validate_snapshot, validate_drawing, stable_drawing_id, same_metadata, level,
)

MINUTE = timedelta(minutes=1)
ET = ZoneInfo("America/New_York")
UTC = timezone.utc
PAIRS = {
    "previous_day": ("pdh", "pdl"),
    "london": ("london_high", "london_low"),
    "overnight": ("overnight_high", "overnight_low"),
    "premarket": ("pmh", "pml"),
}
DRAWABLE = {"active", "final", "developing", "untouched", "approached", "mitigated"}


def _check(condition, message):
    if not condition:
        raise ContractError("chart_levels: " + message)


def _clock(value):
    return time.fromisoformat(value)


def _at(day, clock):
    # Convert each local boundary separately; never subtract 24h in UTC.
    local = datetime.combine(day, clock, ET)
    _check(local.astimezone(UTC).astimezone(ET).replace(tzinfo=None)
           == local.replace(tzinfo=None), "nonexistent local boundary")
    _check(local.replace(fold=0).utcoffset() == local.replace(fold=1).utcoffset(),
           "ambiguous local boundary")
    return local.astimezone(UTC)


def _config(config):
    # No implicit default or substitute session policy. Only the reviewed
    # configuration shape is supported; fail closed on a policy change.
    _check(config["timezones"]["trading"] == "America/New_York", "ET required")
    _check(config["timeframes"]["master"] == "1m" and
           config["validation"]["expected_base_interval_minutes"] == 1,
           "1m master required")
    _check(config["previous_day_levels"]["reference_session"] == "rth",
           "unreviewed previous-day reference")
    sessions = config["sessions"]
    bounds = {name: (_clock(sessions[name]["start"]), _clock(sessions[name]["end"]))
              for name in ("globex", "rth", "london", "overnight", "premarket")}
    _check(bounds["globex"][0] == time(18) and bounds["globex"][1] == time(17)
           and config["week"]["start_day"] == "sunday"
           and config["week"]["end_day"] == "friday"
           and _clock(config["week"]["start_time"]) == bounds["globex"][0]
           and _clock(config["week"]["end_time"]) == bounds["globex"][1],
           "unreviewed trading-date or week convention")
    _check(_clock(config["previous_day_levels"]["available_from"]) == bounds["globex"][0],
           "unreviewed previous-day availability")
    for name, key in (("london", "loh_lol"), ("overnight", "onh_onl"),
                      ("premarket", "pmh_pml")):
        _check(_clock(config["level_availability"][key]) == bounds[name][1],
               "availability differs from window close")
    for name in ("rth", "london", "premarket"):
        start, end = bounds[name]
        _check(start < end <= bounds["globex"][1], "unreviewed daytime window")
    start, end = bounds["overnight"]
    _check(start == bounds["globex"][0] and end < start,
           "unreviewed overnight window")
    return bounds


def _window(day, bounds):
    start, end = bounds
    return (_at(day - timedelta(days=start > end), start), _at(day, end))


def _closures(items):
    result = []
    for pair in items:
        _check(len(pair) == 2, "closure requires two UTC bounds")
        a, b = (utc(x, "approved_closure") for x in pair)
        _check(a < b and not any((x.second or x.microsecond) for x in (a, b)),
               "invalid closure interval")
        result.append((a, b))
    return sorted(result)


def _fully_closed(start, end, closures):
    cursor = start
    for a, b in closures:
        if a <= cursor < b:
            cursor = b
        if cursor >= end:
            return True
    return False


def _previous_rth(day, bounds, closures):
    # Weekends are approved in sessions.yaml. Only explicit, fully closed
    # RTH intervals allow skipping a weekday; missing bars never do.
    prior = day - timedelta(days=1)
    while prior.weekday() >= 5 or _fully_closed(*_window(prior, bounds), closures):
        prior -= timedelta(days=1)
    return prior


def _visible_bars(candles, instrument, cutoff):
    bars = {}
    for raw in candles:
        # Late receipts are not visible at this cutoff, even for earlier bars.
        if utc(raw["received_at_utc"], "candle.receipt") > cutoff:
            continue
        bar = validate_candle(raw, instrument, cutoff.isoformat())
        _check(bar["timeframe"] == "1m", "only base candles accepted")
        start = utc(bar["open_utc"], "candle.open")
        _check(not (start.second or start.microsecond), "unaligned minute")
        if not bar["completed"]:
            continue
        _check(start not in bars, "duplicate completed minute")
        bars[start] = bar
    return bars


def _feed_fresh(feed, bars, cutoff, instrument):
    if feed is None:
        return False
    f = validate_feed(feed, cutoff.isoformat())
    if not bars or f["freshness"] != "fresh" or f["connection"] != "connected":
        return False
    if not (instrument["metadata_verified"] or instrument["data_source"] == "synthetic"):
        return False
    limit = f["max_completed_age_seconds"]
    age = (cutoff - (max(bars) + MINUTE)).total_seconds()
    last_receipt = max(utc(b["received_at_utc"], "candle.receipt") for b in bars.values())
    return (limit is not None and f["completed_age_seconds"] == age
            and age <= limit and f["last_received_utc"] is not None
            and last_receipt <= utc(f["last_received_utc"], "feed.receipt"))


def _range(start, end, cutoff, bars, closures):
    report = {"start_utc": start.isoformat(), "end_utc": end.isoformat(),
              "status": "unavailable", "reason": None, "expected_minutes": 0,
              "observed_minutes": 0, "missing_minutes": 0,
              "first_missing_utc": None, "known_at_utc": None}
    if cutoff < start + MINUTE:
        report["reason"] = "not_started_or_no_completed_minute"
        return report, None
    # A shortened session changes the meaning of the configured extreme.
    # Until the owner approves that policy, don't silently shorten it.
    if any(a < end and b > start for a, b in closures):
        report["reason"] = "approved_closure_intersects_window"
        return report, None
    stop = min(end, cutoff.replace(second=0, microsecond=0))
    count = int((stop - start) / MINUTE)
    expected = [start + n * MINUTE for n in range(count)]
    missing = [t for t in expected if t not in bars]
    report.update(expected_minutes=count, observed_minutes=count-len(missing),
                  missing_minutes=len(missing),
                  first_missing_utc=missing[0].isoformat() if missing else None)
    if missing:
        report["reason"] = "missing_completed_minutes"
        return report, None
    if not expected:
        report["reason"] = "no_completed_minutes"
        return report, None
    visible = [bars[t] for t in expected]
    known = max(utc(b["received_at_utc"], "candle.receipt") for b in visible)
    status = "final" if cutoff >= end else "developing"
    report.update(status=status, known_at_utc=known.isoformat())
    return report, (max(b["high"] for b in visible), min(b["low"] for b in visible))


def _drawing(item, instrument, session_id, cutoff, fresh):
    dtype = ("horizontal_line" if item["zone"]["lower"] == item["zone"]["upper"]
             else "zone")
    return validate_drawing(dict(
        id=stable_drawing_id(instrument, session_id, item["id"], dtype),
        type=dtype, label=item["label"], zone=deepcopy(item["zone"]),
        timeframe=item["timeframe"], scenario_id=None, source=item["source"],
        status="active" if fresh else "stale",
        available_at_utc=item["available_at_utc"]), instrument, cutoff.isoformat())


def _existing(snapshot, selected_ids, instrument, session_id, cutoff):
    result = {"support_resistance": None, "liquidity": None}
    reasons = {}
    if snapshot is None or selected_ids is None:
        return result, {"structural": "no_authorized_selection"}
    s = validate_snapshot(snapshot)
    _check(same_metadata(s["instrument"], instrument), "structural contract mismatch")
    _check(s["session_id"] == session_id, "structural session mismatch")
    if utc(s["as_of_utc"], "structural.cutoff") != cutoff:
        return result, {"structural": "selection_not_current_at_cutoff"}
    if s["feed"]["freshness"] != "fresh":
        return result, {"structural": "selection_source_not_fresh"}
    for key in result:
        ids = selected_ids.get(key)
        if ids is None or s[key] is None:
            reasons[key] = "selection_or_source_unavailable"
            continue
        _check(len(ids) == len(set(ids)), "duplicate selected IDs")
        lookup = {v["id"]: v for v in s[key]}
        _check(set(ids) <= lookup.keys(), "unknown selected level")
        result[key] = [deepcopy(lookup[i]) for i in sorted(ids)]
    return result, reasons


def calculate_chart_levels(candles, *, instrument, session_id, as_of_utc,
                           sessions_config, feed=None, approved_closures=(),
                           validated_context=None, selected_ids=None):
    """Return canonical level/drawing records plus non-wire readiness diagnostics.

    Caller supplies exact normalized MNQ candles, current canonical session ID,
    reviewed session config, and optional feed health. Only completed minutes
    known by cutoff count; a provisional candle never changes extrema.
    Structural inputs are an explicitly selected set of already validated
    canonical records, not a new significance or liquidity-ranking algorithm.
    No state, I/O, SNR, runtime or trading dependencies.
    """
    instrument = validate_instrument(instrument)
    _check(isinstance(session_id, str) and bool(session_id.strip()), "session ID required")
    cutoff = utc(as_of_utc, "chart_levels.as_of")
    bounds = _config(sessions_config)
    closures = _closures(approved_closures)
    bars = _visible_bars(candles, instrument, cutoff)
    fresh = _feed_fresh(feed, bars, cutoff, instrument)
    local = cutoff.astimezone(ET)
    day = local.date() + timedelta(days=local.time() >= bounds["globex"][0])
    prior = _previous_rth(day, bounds["rth"], closures)
    globex_start, globex_end = _window(day, bounds["globex"])
    active_session = day.weekday() < 5 and globex_start <= cutoff < globex_end
    windows = {"previous_day": _window(prior, bounds["rth"])}
    windows.update({k: _window(day, bounds[k]) for k in PAIRS if k != "previous_day"})
    levels, reports = [], {}
    for name, (start, end) in windows.items():
        report, values = _range(start, end, cutoff, bars, closures)
        if not active_session:
            report.update(status="unavailable", reason="outside_configured_globex",
                          known_at_utc=None)
            values = None
        if values is not None:
            known = utc(report["known_at_utc"], "level.known")
            if name == "previous_day":
                known = max(known, globex_start)
                report["known_at_utc"] = known.isoformat()
            for label, value in zip(PAIRS[name], values):
                item = dict(id="session:"+label, kind="session_level", label=label,
                            timeframe="session", zone={"lower": value, "upper": value},
                            source="independent.sessions."+name, status=report["status"],
                            available_at_utc=known.isoformat())
                level(item, instrument, cutoff.isoformat(), "chart_level")
                levels.append(item)
        reports[name] = report
    existing, reasons = _existing(validated_context if active_session else None,
                                  selected_ids, instrument, session_id, cutoff)
    drawings = []
    by_id = {}
    for item in levels + (existing["support_resistance"] or []) + (existing["liquidity"] or []):
        if item["status"] not in DRAWABLE:
            continue
        drawing = _drawing(item, instrument, session_id, cutoff, fresh)
        key = drawing["id"]
        _check(key not in by_id or by_id[key] == drawing, "conflicting drawing identity")
        if key not in by_id:
            by_id[key] = drawing
            drawings.append(drawing)
    return dict(trading_date=day.isoformat(), previous_rth_date=prior.isoformat(),
                session_id=session_id, instrument=instrument, as_of_utc=cutoff.isoformat(),
                fresh=fresh, levels=levels, drawings=drawings, readiness=reports,
                structural_unavailable=reasons, **existing)
