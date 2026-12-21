"""Independent Live First wire contract. Not the legacy market_state schema.

All inputs/outputs are JSON values. Validators return detached copies, never mutate
the caller. Consumers must persist the validated bytes append-only.
"""
from __future__ import annotations

import hashlib
from collections import OrderedDict
from threading import Lock
import json
import math
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

SCHEMA_VERSION = "1.0.0"
CONTRACT_TYPE = "mnq-live"
TIMEFRAMES = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240}
SETUP_STATES = ("WAIT", "WATCH", "READY", "ENTRY VALID", "INVALIDATED", "NO ANALYSIS")
DIRECTIONS = ("bullish", "bearish", "neutral")
SOURCES = ("synthetic", "projectx_live", "projectx_history", "recorded", "reconstructed")
SNR_VERSION = "signed-close14-wilder-atr14-v1"

# CME Globex equity-index session: opens 18:00 America/New_York, closes 17:00 the
# next day, with the 17:00-18:00 maintenance halt between sessions. Higher
# timeframes divide this session, not the UTC day. For 1m..1h the session buckets
# coincide with UTC buckets (the open is on a whole hour in both EST and EDT); 4h
# buckets open at 18:00, 22:00, 02:00, 06:00, 10:00 and 14:00 ET, and the final
# 14:00-17:00 ET bucket is shortened to three hours by the session close. Wall
# clock arithmetic in America/New_York keeps the boundaries correct across DST.
SESSION_TZ = ZoneInfo("America/New_York")
SESSION_OPEN_HOUR = 18
SESSION_MINUTES = 23 * 60
SESSION_ALIGNED = frozenset({"4h"})


def _session_open(local):
    day = local.date() if local.hour >= SESSION_OPEN_HOUR else local.date() - timedelta(days=1)
    return datetime(day.year, day.month, day.day, SESSION_OPEN_HOUR)


def _wall_to_utc(naive):
    return naive.replace(tzinfo=SESSION_TZ).astimezone(timezone.utc)


def session_bucket(timeframe, t):
    """(open, close) UTC of the session bucket of `timeframe` containing instant t,
    or None when t falls in the 17:00-18:00 ET halt (no bucket)."""
    require(timeframe in TIMEFRAMES, "timeframe", "unsupported timeframe")
    n = TIMEFRAMES[timeframe]
    if timeframe not in SESSION_ALIGNED:
        start = datetime.fromtimestamp(int(t.timestamp()) // (n*60) * n*60, timezone.utc)
        return start, start + timedelta(minutes=n)
    local = t.astimezone(SESSION_TZ).replace(tzinfo=None)
    opened = _session_open(local)
    offset = (local - opened).total_seconds() / 60
    if offset >= SESSION_MINUTES:
        return None
    k = int(offset // n)
    return (_wall_to_utc(opened + timedelta(minutes=n*k)),
            _wall_to_utc(opened + timedelta(minutes=min(n*(k+1), SESSION_MINUTES))))


def candle_close(timeframe, open_utc):
    """Close of the candle opening at open_utc. 4h candles must open on a CME
    session boundary; the last one of each session closes at 17:00 ET."""
    if timeframe not in SESSION_ALIGNED:
        return open_utc + timedelta(minutes=TIMEFRAMES[timeframe])
    bounds = session_bucket(timeframe, open_utc)
    require(bounds is not None and bounds[0] == open_utc, "candle", "not CME session aligned")
    return bounds[1]


# Records written before session alignment used full UTC 4h buckets (opens at
# 00/04/08/12/16/20 UTC). Those opens never coincide with a session 4h open
# (22:00 or 23:00 UTC + 4k hours), so a record's convention is unambiguous. They
# are accepted only inside legacy_utc_4h_records(), which audits of stored ledgers
# use; live aggregation, publication and recording stay session aligned.
_LEGACY_UTC_4H = ContextVar("legacy_utc_4h_records", default=False)


@contextmanager
def legacy_utc_4h_records():
    """Read-only scope accepting legacy UTC-aligned full 4h candle/SNR records."""
    token = _LEGACY_UTC_4H.set(True)
    try:
        yield
    finally:
        _LEGACY_UTC_4H.reset(token)


def recorded_close(timeframe, open_utc):
    """Close of a candle record: session aligned, or inside legacy_utc_4h_records()
    a legacy full UTC 4h bucket."""
    n = TIMEFRAMES[timeframe]
    if (timeframe in SESSION_ALIGNED and _LEGACY_UTC_4H.get()
            and int(open_utc.timestamp()) % (n * 60) == 0 and open_utc.microsecond == 0):
        return open_utc + timedelta(minutes=n)
    return candle_close(timeframe, open_utc)


TRADING_SESSION_OPEN_WEEKDAYS = frozenset({6, 0, 1, 2, 3})  # sessions open Sun-Thu 18:00 ET


def is_scheduled_trading_minute(t):
    """True when instant t lies in a regularly scheduled CME equity session: not in
    the 17:00-18:00 ET halt and not in the Friday 17:00 to Sunday 18:00 ET weekend.
    Holiday closures are not known here; they must come from reviewed closures."""
    local = t.astimezone(SESSION_TZ).replace(tzinfo=None)
    opened = _session_open(local)
    return ((local - opened).total_seconds() < SESSION_MINUTES * 60
            and opened.weekday() in TRADING_SESSION_OPEN_WEEKDAYS)


def is_session_open(t):
    local = t.astimezone(SESSION_TZ)
    return (local.weekday() in TRADING_SESSION_OPEN_WEEKDAYS
            and (local.hour, local.minute, local.second, local.microsecond)
            == (SESSION_OPEN_HOUR, 0, 0, 0))


def session_open_at_or_after(t):
    """First CME session open (18:00 ET) at or after instant t."""
    local = t.astimezone(SESSION_TZ).replace(tzinfo=None)
    candidate = _wall_to_utc(_session_open(local))
    day = _session_open(local)
    while candidate < t or not is_session_open(candidate):
        day += timedelta(days=1)
        candidate = _wall_to_utc(day)
    return candidate


def session_open_days_before(t, days):
    """First regular session open at or after the calendar-day lookback bound."""
    require(is_session_open(t), "session", "session open required")
    local = t.astimezone(SESSION_TZ).replace(tzinfo=None)
    return session_open_at_or_after(_wall_to_utc(local - timedelta(days=days)))


def session_buckets_between(timeframe, start, end):
    """Every session bucket of `timeframe` intersecting [start, end)."""
    out, t = [], start
    while t < end:
        bounds = session_bucket(timeframe, t)
        if bounds is None:  # inside the halt: jump to the next session open
            local = t.astimezone(SESSION_TZ).replace(tzinfo=None)
            t = _wall_to_utc(_session_open(local) + timedelta(days=1))
            continue
        out.append(bounds)
        t = bounds[1]
    return out


class ContractError(ValueError):
    """Malformed, incompatible or causally unsafe contract."""


def require(ok, path, message):
    if not ok:
        raise ContractError(f"{path}: {message}")


def object_fields(value, required, path, optional=()):
    require(isinstance(value, dict), path, "expected object")
    missing = set(required) - value.keys()
    extra = value.keys() - set(required) - set(optional)
    require(not missing and not extra, path, f"missing={sorted(missing)} unknown={sorted(extra)}")


def string(value, path):
    require(isinstance(value, str) and bool(value.strip()), path, "expected nonempty string")
    return value


def enum(value, choices, path):
    require(value in tuple(choices), path, f"expected one of {choices}")


def number(value, path, minimum=None):
    require(type(value) in (int, float) and (type(value) is int or math.isfinite(value)), path, "expected finite number")
    if minimum is not None:
        require(value >= minimum, path, f"must be >= {minimum}")
    return Decimal(str(value))


def integer(value, path, minimum=0):
    require(type(value) is int and value >= minimum, path, f"expected integer >= {minimum}")


def array(value, path):
    require(isinstance(value, list), path, "expected array")
    return value


def strings(value, path):
    for item in array(value, path):
        string(item, path)
    require(len(set(value)) == len(value), path, "duplicate values")


def utc(value, path):
    string(value, path)
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ContractError(f"{path}: invalid timestamp") from exc
    require(result.utcoffset() == timedelta(0) and "T" in value, path, "UTC timestamp required")
    return result


def detached(value):
    try:
        return json.loads(json.dumps(value, allow_nan=False))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ContractError("not finite JSON") from exc


def canonical_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def source_namespace(instrument):
    source = instrument["data_source"]
    return "projectx" if source in ("projectx_live","projectx_history") else source


def identity(instrument):
    return (instrument["symbol"], instrument["contract_id"], instrument["rollover_id"],
            source_namespace(instrument))


def same_metadata(left, right):
    return identity(left) == identity(right) and all(left[k] == right[k] for k in left if k != "data_source")


def validate_instrument(value):
    p = "instrument"
    object_fields(value, ("symbol", "contract_id", "contract_name", "tick_size", "tick_value",
                          "point_multiplier", "currency", "rollover_id", "data_source",
                          "metadata_verified"), p)
    require(value["symbol"] == "MNQ", p, "MNQ required")
    for k in ("contract_id", "contract_name", "rollover_id"):
        string(value[k], p+"."+k)
    require(value["contract_name"].startswith("MNQ"), p, "MNQ contract name required")
    enum(value["data_source"], SOURCES, p)
    require(type(value["metadata_verified"]) is bool, p, "metadata_verified boolean")
    for k, expected in (("tick_size", ".25"), ("tick_value", ".50"), ("point_multiplier", "2")):
        require(number(value[k], p+"."+k) == Decimal(expected), p, "MNQ metadata mismatch")
    require(value["currency"] == "USD", p, "MNQ currency USD required")
    if value["data_source"] == "synthetic":
        require(value["contract_id"].startswith("SYNTH:MNQ:") and not value["metadata_verified"], p,
                "synthetic identity required; never provider-verified")
    else:
        require(not value["contract_id"].startswith("SYNTH:"), p, "synthetic contract forbidden")
        if value["data_source"].startswith("projectx"):
            require(value["contract_id"].startswith("CON.F.US.MNQ."), p, "ProjectX MNQ identity required")
    return detached(value)


def price(value, instrument, path):
    n = number(value, path)
    require(n % Decimal(str(instrument["tick_size"])) == 0, path, "off tick grid")
    return n


def zone(value, instrument, path):
    object_fields(value, ("lower", "upper"), path)
    lo = price(value["lower"], instrument, path+".lower")
    hi = price(value["upper"], instrument, path+".upper")
    require(lo <= hi, path, "inverted zone")
    return lo, hi


def validate_candle(value, instrument=None, as_of=None):
    p = "candle"
    object_fields(value, ("instrument", "timeframe", "open_utc", "close_utc", "available_at_utc",
                          "received_at_utc", "completed", "open", "high", "low", "close", "volume"), p)
    own = validate_instrument(value["instrument"])
    if instrument is not None:
        require(same_metadata(own, validate_instrument(instrument)), p, "contract/source/metadata mismatch")
    enum(value["timeframe"], TIMEFRAMES, p)
    start, end, available, received = [utc(value[k], p+"."+k) for k in
        ("open_utc", "close_utc", "available_at_utc", "received_at_utc")]
    require(end == recorded_close(value["timeframe"], start), p, "wrong duration")
    require(start <= available <= received, p, "invalid visibility times")
    require(type(value["completed"]) is bool, p, "completed boolean")
    require((end <= available) if value["completed"] else (available < end), p, "completion timing")
    if as_of is not None:
        require(received <= utc(as_of, p+".as_of"), p, "future receipt")
    o,h,l,c = [price(value[k], own, p+"."+k) for k in ("open","high","low","close")]
    require(l <= min(o,c) <= max(o,c) <= h, p, "invalid OHLC")
    if value["volume"] is not None:
        integer(value["volume"], p+".volume")
    return detached(value)


# B02: a successful series validation is a pure function of the exact bytes of
# every candle, the expected instrument, timeframe, as-of and the legacy-4h read
# scope. Identical inputs are re-validated up to 8 times per runtime cycle, so
# successes (never failures) are memoised by a digest of those exact inputs.
# Any changed byte, field, cutoff or scope misses the cache and is validated in
# full. Bounded; thread safe.
_SERIES_MEMO = OrderedDict()
_SERIES_MEMO_LOCK = Lock()
_SERIES_MEMO_SIZE = 16


def _series_key(candles, instrument, timeframe, as_of):
    h = hashlib.sha256()
    for part in (instrument, timeframe, as_of, _LEGACY_UTC_4H.get(), len(candles)):
        h.update(canonical_bytes(part)); h.update(b"\x00")
    for c in candles:
        h.update(canonical_bytes(c)); h.update(b"\x00")
    return h.digest()


def validate_candle_series(candles, instrument, timeframe, as_of=None):
    """Strict normalized series; gaps are returned, duplicates/order errors rejected.
    Gaps are calendar-agnostic and must be classified by the feed/session owner.
    """
    try:
        key = _series_key(candles, instrument, timeframe, as_of)
    except (TypeError, ValueError, OverflowError):
        key = None  # not canonical JSON: the full validation below rejects it
    if key is not None:
        with _SERIES_MEMO_LOCK:
            hit = _SERIES_MEMO.get(key)
            if hit is not None:
                _SERIES_MEMO.move_to_end(key)
                return list(hit)
    gaps = _validate_candle_series(candles, instrument, timeframe, as_of)
    if key is not None:
        with _SERIES_MEMO_LOCK:
            _SERIES_MEMO[key] = tuple(gaps)
            while len(_SERIES_MEMO) > _SERIES_MEMO_SIZE:
                _SERIES_MEMO.popitem(last=False)
    return gaps


def _validate_candle_series(candles, instrument, timeframe, as_of=None):
    validate_instrument(instrument)
    enum(timeframe, TIMEFRAMES, "timeframe")
    previous = None
    gaps = []
    for c in candles:
        validate_candle(c, instrument, as_of)
        require(c["timeframe"] == timeframe and c["completed"], "series", "completed single timeframe")
        start = utc(c["open_utc"], "series.open")
        if previous is not None:
            require(start >= previous, "series", "duplicate/overlapping/out-of-order candle")
            if start > previous:
                gaps.append((previous.isoformat(), start.isoformat()))
        previous = utc(c["close_utc"], "series.close")
    return gaps


def snr_direction(value):
    v = number(value, "snr.value")
    return "bullish" if v > Decimal("1.25") else "bearish" if v < Decimal("-1.25") else "neutral"


def validate_snr(value, as_of):
    p = "snr"
    object_fields(value, ("timeframe", "value", "direction", "slope", "change", "history",
                          "candle_utc", "available_at_utc", "completed", "availability",
                          "calculation_version"), p)
    enum(value["timeframe"], TIMEFRAMES, p)
    enum(value["availability"], ("available","warmup","missing","zero_atr","unavailable"), p)
    require(value["calculation_version"] == SNR_VERSION, p, "unexpected signed SNR version")
    cutoff = utc(as_of, p)
    if value["availability"] == "available":
        require(value["direction"] == snr_direction(value["value"]), p, "direction/value mismatch")
        candle = utc(value["candle_utc"], p)
        known = utc(value["available_at_utc"], p)
        require(type(value["completed"]) is bool and candle <= known <= cutoff, p, "visibility")
        end = recorded_close(value["timeframe"], candle)
        require((end <= known) if value["completed"] else (known < end), p, "completion timing")
    else:
        require(all(value[k] is None for k in ("value","direction","slope","change","candle_utc",
                                                "available_at_utc","completed")), p, "unavailable must be null")
    for k in ("slope","change"):
        if value[k] is not None:
            number(value[k], p+"."+k)
    previous = None
    for sample in array(value["history"], p):
        object_fields(sample, ("candle_utc","available_at_utc","value"), p)
        t = utc(sample["candle_utc"], p)
        known = utc(sample["available_at_utc"], p)
        require(recorded_close(value["timeframe"], t) <= known <= cutoff
                and (previous is None or t > previous), p, "history not causal/ordered")
        number(sample["value"], p)
        if value["availability"] == "available":
            require(t <= candle and (t != candle or value["completed"]), p, "history newer than current reading")
        previous = t
    return detached(value)


def evidence(value, as_of, path):
    object_fields(value, ("id","kind","description","observed_at_utc","available_at_utc","completed"), path)
    for k in ("id","kind","description"):
        string(value[k], path+"."+k)
    require(utc(value["observed_at_utc"], path) <= utc(value["available_at_utc"], path)
            <= utc(as_of, path), path, "future evidence")
    require(type(value["completed"]) is bool, path, "completed boolean")


def level(value, instrument, as_of, path):
    object_fields(value, ("id","kind","label","timeframe","zone","source","status","available_at_utc"), path)
    for k in ("id","kind","label","source","status"):
        string(value[k], path+"."+k)
    enum(value["timeframe"], (*TIMEFRAMES, "1d", "session"), path)
    zone(value["zone"], instrument, path)
    require(utc(value["available_at_utc"], path) <= utc(as_of, path), path, "future level")


def validate_feed(value, as_of):
    p = "feed"
    object_fields(value, ("connection","freshness","last_received_utc","age_seconds","completed_age_seconds","max_completed_age_seconds","reason","warnings"), p)
    enum(value["connection"], ("connected","disconnected","reconnecting","unknown"), p)
    enum(value["freshness"], ("fresh","stale","unknown","degraded"), p)
    if value["last_received_utc"] is None:
        require(value["age_seconds"] is None and value["freshness"] != "fresh", p, "unknown receipt")
    else:
        age = (utc(as_of,p)-utc(value["last_received_utc"],p)).total_seconds()
        require(number(value["age_seconds"],p,0) == Decimal(str(age)), p, "incorrect age")
    if value["freshness"] == "fresh":
        require(value["connection"] == "connected", p, "fresh feed must be connected")
    for k in ("completed_age_seconds","max_completed_age_seconds"):
        if value[k] is not None:
            number(value[k],p+"."+k,0)
    if value["reason"] is not None:
        string(value["reason"],p)
    strings(value["warnings"],p)
    return detached(value)


def validate_scenario(value, instrument, as_of):
    p = "scenario"
    object_fields(value, ("id","direction","family","preference","state","evidence_ids",
                          "htf_context","ltf_momentum","confirmations","entry_zone","stop_loss",
                          "targets","invalidation_conditions","risk_distance_points","risk_warnings"), p)
    for k in ("id","family","htf_context","ltf_momentum"):
        string(value[k],p+"."+k)
    enum(value["direction"], ("long","short"),p)
    enum(value["preference"], ("preferred","alternative"),p)
    enum(value["state"],SETUP_STATES,p)
    for k in ("evidence_ids","invalidation_conditions","risk_warnings"):
        strings(value[k],p+"."+k)
    ids = []
    for c in array(value["confirmations"],p):
        object_fields(c,("id","description","status","evidence_id"),p)
        ids.append(string(c["id"],p))
        string(c["description"],p)
        enum(c["status"],("outstanding","completed"),p)
        if c["status"] == "completed":
            string(c["evidence_id"],p)
        else:
            require(c["evidence_id"] is None,p,"outstanding confirmation has evidence")
    require(len(set(ids)) == len(ids),p,"duplicate confirmation")
    targets = array(value["targets"],p)
    require(len(targets) <= 4,p,"maximum four targets")
    for t in targets:
        level(t,instrument,as_of,p+".target")
    require(len({t["id"] for t in targets}) == len(targets),p,"duplicate targets")
    entry, stop, risk = value["entry_zone"],value["stop_loss"],value["risk_distance_points"]
    if entry is not None:
        lo,hi = zone(entry,instrument,p+".entry_zone")
    if stop is not None:
        stop = price(stop,instrument,p+".stop_loss")
    if entry is not None and stop is not None:
        long = value["direction"] == "long"
        require(stop < lo if long else stop > hi,p,"stop must be beyond entry zone")
        expected = hi-stop if long else stop-lo
        require(number(risk,p,0) == expected,p,"risk must be worst-case entry-zone distance")
        for t in targets:
            low,high = zone(t["zone"],instrument,p)
            require(low > hi if long else high < lo,p,"target not ahead of entry zone")
    else:
        require(risk is None,p,"risk unavailable without entry and stop")
    if value["state"] == "ENTRY VALID":
        require(entry is not None and stop is not None and ids and
                all(c["status"] == "completed" for c in value["confirmations"]) and
                bool(value["invalidation_conditions"]),p,"entry requires completed checklist and structure")
    return detached(value)


def validate_drawing(value, instrument, as_of):
    p = "drawing"
    object_fields(value, ("id","type","label","zone","timeframe","scenario_id","source","status","available_at_utc"),p)
    enum(value["type"], ("horizontal_line","zone"),p)
    enum(value["status"], ("active","stale","invalidated","reached"),p)
    for k in ("id","label","source"):
        string(value[k],p)
    enum(value["timeframe"], (*TIMEFRAMES,"1d","session"),p)
    lo,hi = zone(value["zone"],instrument,p)
    if value["type"] == "horizontal_line":
        require(lo == hi,p,"line requires equal boundaries")
    if value["scenario_id"] is not None:
        string(value["scenario_id"],p)
    require(utc(value["available_at_utc"],p) <= utc(as_of,p),p,"future drawing")
    return detached(value)


def validate_snapshot(value, *, expected_namespace=None, expected_analysis_origin=None):
    p = "snapshot"
    object_fields(value, ("contract_type","schema_version","snapshot_id","session_id","sequence",
                          "revision","supersedes_id","as_of_utc","analysis_at_utc","session_et",
                          "instrument","feed","last_completed_candle","provisional_candle","timeframes",
                          "htf_context","ltf_momentum","alignment","levels","liquidity","fair_value_gaps",
                          "support_resistance","draw_on_liquidity","preferred_scenario","alternative_scenario",
                          "setup_state","drawings","warnings","observations","provenance"),p)
    require(value["contract_type"] == CONTRACT_TYPE and value["schema_version"] == SCHEMA_VERSION,p,
            "unknown contract/version (legacy v1 is distinct)")
    for k in ("snapshot_id","session_id"):
        string(value[k],p+"."+k)
    integer(value["sequence"],p,1)
    integer(value["revision"],p)
    if value["revision"] == 0:
        require(value["supersedes_id"] is None,p,"initial revision cannot supersede")
    else:
        string(value["supersedes_id"],p)
        require(value["supersedes_id"] != value["snapshot_id"],p,"self revision")
    cutoff = value["as_of_utc"]
    require(utc(cutoff,p) <= utc(value["analysis_at_utc"],p),p,"analysis before cutoff")
    se = value["session_et"]
    object_fields(se,("timezone","timestamp","trading_date","phase"),p)
    require(se["timezone"] == "America/New_York",p,"ET required")
    local = utc(cutoff,p).astimezone(ZoneInfo("America/New_York"))
    require(se["timestamp"] == local.isoformat(),p,"incorrect ET timestamp")
    expected_day = (local.date()+timedelta(days=local.hour>=18)).isoformat()
    require(se["trading_date"] == expected_day,p,"incorrect trading date")
    enum(se["phase"],("premarket","rth","overnight","other"),p)
    instrument = validate_instrument(value["instrument"])
    if expected_namespace is not None:
        require(source_namespace(instrument) == expected_namespace,p,"unexpected consumer source namespace")
    feed = validate_feed(value["feed"],cutoff)
    for k, completed in (("last_completed_candle",True),("provisional_candle",False)):
        c = value[k]
        if c is not None:
            validate_candle(c,instrument,cutoff)
            require(c["completed"] is completed and c["timeframe"] == "1m",p,"wrong base candle type")
            require(feed["last_received_utc"] is not None and utc(c["received_at_utc"],p) <=
                    utc(feed["last_received_utc"],p),p,"candle newer than feed receipt")
    a,b = value["last_completed_candle"],value["provisional_candle"]
    completed_age = None if a is None else (utc(cutoff,p)-utc(a["close_utc"],p)).total_seconds()
    require(feed["completed_age_seconds"] == completed_age,p,"incorrect completed candle age")
    if feed["freshness"] == "fresh" and completed_age is not None and feed["max_completed_age_seconds"] is not None:
        require(completed_age <= feed["max_completed_age_seconds"],p,"completed bar exceeds freshness limit")
    if a is not None and b is not None:
        require(utc(a["close_utc"],p) <= utc(b["open_utc"],p),p,"provisional overlaps completed")
    object_fields(value["timeframes"],TIMEFRAMES,p)
    for tf, info in value["timeframes"].items():
        object_fields(info,("structure","snr"),p)
        if info["structure"] is not None:
            evidence(info["structure"],cutoff,p+".structure")
        validate_snr(info["snr"],cutoff)
        require(info["snr"]["timeframe"] == tf,p,"SNR timeframe mismatch")
    for k in ("htf_context","ltf_momentum","alignment"):
        if value[k] is not None:
            string(value[k],p+"."+k)
    for k in ("levels","liquidity","fair_value_gaps","support_resistance"):
        if value[k] is not None:
            for item in array(value[k],p):
                level(item,instrument,cutoff,p+"."+k)
            require(len({x["id"] for x in value[k]}) == len(value[k]),p,"duplicate level IDs")
    if value["draw_on_liquidity"] is not None:
        level(value["draw_on_liquidity"],instrument,cutoff,p+".dol")
    observations = array(value["observations"],p)
    for obs in observations:
        evidence(obs,cutoff,p+".observation")
    lookup = {obs["id"]:obs for obs in observations}
    require(len(lookup) == len(observations),p,"duplicate observation IDs")
    scenario_ids = set()
    for k,pref in (("preferred_scenario","preferred"),("alternative_scenario","alternative")):
        s = value[k]
        if s is None:
            continue
        validate_scenario(s,instrument,cutoff)
        require(s["preference"] == pref and s["id"] not in scenario_ids,p,"scenario identity/preference")
        scenario_ids.add(s["id"])
        require(set(s["evidence_ids"]) <= lookup.keys(),p,"unknown evidence reference")
        for c in s["confirmations"]:
            if c["status"] == "completed":
                require(c["evidence_id"] in lookup and lookup[c["evidence_id"]]["completed"],p,
                        "confirmation requires completed evidence")
        if feed["freshness"] != "fresh":
            require(s["state"] in ("WAIT","NO ANALYSIS","INVALIDATED"),p,"unsafe stale scenario")
        if s["state"] == "ENTRY VALID":
            require(feed["freshness"] == "fresh" and a is not None and feed["max_completed_age_seconds"] is not None and
                    (instrument["metadata_verified"] or instrument["data_source"] == "synthetic"),p,
                    "entry validity blocked by feed/metadata")
    enum(value["setup_state"],SETUP_STATES,p)
    actionable = any(value[k] is not None and value[k]["state"] == "ENTRY VALID"
                     for k in ("preferred_scenario","alternative_scenario"))
    require((value["setup_state"] == "ENTRY VALID") == actionable,p,"entry-valid state/scenario mismatch")
    if feed["freshness"] != "fresh":
        require(value["setup_state"] in ("WAIT","NO ANALYSIS","INVALIDATED"),p,"unsafe stale state")
    drawing_ids = set()
    for d in array(value["drawings"],p):
        validate_drawing(d,instrument,cutoff)
        require(d["id"] not in drawing_ids,p,"duplicate drawing ID")
        drawing_ids.add(d["id"])
        require(d["scenario_id"] is None or d["scenario_id"] in scenario_ids,p,"unknown scenario")
    strings(value["warnings"],p)
    prov = value["provenance"]
    object_fields(prov,("analysis_origin","strategy_version","config_version","dataset_id"),p)
    enum(prov["analysis_origin"],("manual_example","engine_recorded","engine_reconstructed"),p)
    if expected_analysis_origin is not None:
        require(prov["analysis_origin"] == expected_analysis_origin,p,"unexpected consumer analysis origin")
    for k in ("strategy_version","config_version","dataset_id"):
        string(prov[k],p)
    require((prov["analysis_origin"] != "manual_example") or instrument["data_source"] == "synthetic",p,
            "manual examples only synthetic")
    return detached(value)


def validate_snapshot_sequence(values):
    """One session stream; revisions append, never replace. Rollover starts new stream."""
    previous = None
    seen = {}
    for item in values:
        current = validate_snapshot(item)
        sid = current["snapshot_id"]
        require(sid not in seen,"sequence","duplicate snapshot ID")
        if previous is not None:
            require(current["session_id"] == previous["session_id"] and
                    current["session_et"]["trading_date"] == previous["session_et"]["trading_date"] and
                    same_metadata(current["instrument"], previous["instrument"]), "sequence",
                    "session/contract changed")
            require(current["sequence"] > previous["sequence"] and
                    utc(current["analysis_at_utc"],"sequence") >= utc(previous["analysis_at_utc"],"sequence"),
                    "sequence","nonmonotonic publication")
            require(utc(current["as_of_utc"],"sequence") >= utc(previous["as_of_utc"],"sequence"),
                    "sequence","nonmonotonic cutoff; use separate reconstruction stream")
        if current["revision"]:
            old = seen.get(current["supersedes_id"])
            require(old is not None and old["revision"]+1 == current["revision"] and
                    old["as_of_utc"] == current["as_of_utc"],"sequence","invalid revision parent")
            require(not any(x["supersedes_id"] == old["snapshot_id"] for x in seen.values()),
                    "sequence","revision fork")
        seen[sid] = current
        previous = current


def snapshots_visible_at(values, cursor_utc):
    """Original publication order, not newest revision at a historical cutoff."""
    values = list(values)
    validate_snapshot_sequence(values)
    cursor = utc(cursor_utc,"cursor")
    return [detached(v) for v in values if utc(v["analysis_at_utc"],"snapshot") <= cursor]


def stable_drawing_id(instrument, session_id, level_id, drawing_type):
    validate_instrument(instrument)
    return "drawing:"+digest([identity(instrument),session_id,level_id,drawing_type])[:24]


def topstep_lines(snapshot, contract_id, *, allow_synthetic=False):
    """Pure local export data; no browser/network calls or permission changes."""
    s = validate_snapshot(snapshot)
    require(s["instrument"]["contract_id"] == contract_id,"drawing","chart contract mismatch")
    require(s["feed"]["freshness"] == "fresh","drawing","stale snapshot")
    require(s["instrument"]["metadata_verified"] or (allow_synthetic and s["instrument"]["data_source"] == "synthetic"),
            "drawing","unverified metadata or synthetic export not explicitly enabled")
    return [{"id":d["id"],"label":d["label"],"price":d["zone"]["lower"]}
            for d in s["drawings"] if d["type"] == "horizontal_line" and d["status"] == "active"]


def risk_amount(instrument, points, quantity, execution_cost_usd=None):
    """Gross structural risk and optional estimated total costs, not P&L or a stop rule."""
    i = validate_instrument(instrument)
    require(i["metadata_verified"] or i["data_source"] == "synthetic","risk","unverified metadata")
    integer(quantity,"quantity",1)
    distance = number(points,"points",0)
    require(distance % Decimal(str(i["tick_size"])) == 0,"risk","off tick grid")
    gross = distance * Decimal(str(i["point_multiplier"])) * quantity
    total = None if execution_cost_usd is None else gross+number(execution_cost_usd,"cost",0)
    return {"gross_usd":str(gross),"total_usd":None if total is None else str(total)}


def validate_record_event(value, instrument):
    """Recording envelope for feed/rollover/restart/snapshot and manual journal associations.
    No execution inference or order API. Event reference IDs are resolved by the recorder.
    """
    p = "event"
    object_fields(value,("contract_type","schema_version","event_id","session_id","sequence","kind",
                         "occurred_at_utc","available_at_utc","instrument","origin","snapshot_id",
                         "related_event_id","trade_id","details"),p)
    require(value["contract_type"] == CONTRACT_TYPE and value["schema_version"] == SCHEMA_VERSION,p,"version")
    for k in ("event_id","session_id"):
        string(value[k],p)
    integer(value["sequence"],p,1)
    require(same_metadata(validate_instrument(value["instrument"]), validate_instrument(instrument)),p,
            "event contract mismatch")
    require(utc(value["occurred_at_utc"],p) <= utc(value["available_at_utc"],p),p,"event chronology")
    enum(value["kind"],("candle","feed","snapshot","revision","rollover","restart","observation",
                         "practice_trade","manual_fill","journal_note","coach_review"),p)
    enum(value["origin"],("synthetic","recorded","reconstructed","practice","manual_actual"),p)
    for k in ("snapshot_id","related_event_id","trade_id"):
        if value[k] is not None:
            string(value[k],p)
    require((value["origin"] == "synthetic") == (instrument["data_source"] == "synthetic")
            or (value["origin"] == "practice" and instrument["data_source"] == "synthetic"),p,"source isolation")
    if value["kind"] in ("practice_trade","manual_fill"):
        require(value["origin"] == ("practice" if value["kind"] == "practice_trade" else "manual_actual"),p,
                "execution/practice origin mismatch")
        string(value["trade_id"],p)
        d = value["details"]
        object_fields(d,("side","quantity","price","fees_usd","reason"),p,
                      ("fill_id","plan_snapshot_id","execution_cost_source"))
        enum(d["side"],("buy","sell"),p)
        integer(d["quantity"],p,1)
        price(d["price"],instrument,p)
        if d["fees_usd"] is not None:
            number(d["fees_usd"],p,0)
        if d["reason"] is not None:
            string(d["reason"],p)
        for k in ("fill_id","plan_snapshot_id","execution_cost_source"):
            if d.get(k) is not None:
                string(d[k],p)
    elif value["kind"] == "candle":
        object_fields(value["details"],("candle",),p)
        validate_candle(value["details"]["candle"],instrument,value["available_at_utc"])
    elif value["kind"] in ("snapshot","revision"):
        object_fields(value["details"],("snapshot_digest",),p)
        string(value["snapshot_id"],p)
        h = string(value["details"]["snapshot_digest"],p)
        require(len(h)==64 and all(x in "0123456789abcdef" for x in h),p,"invalid snapshot digest")
    elif value["kind"] == "rollover":
        object_fields(value["details"],("next_instrument",),p)
        next_i = validate_instrument(value["details"]["next_instrument"])
        require(next_i["contract_id"] != instrument["contract_id"] and
                source_namespace(next_i) == source_namespace(instrument),p,"rollover must change same-source contract")
    elif value["kind"] == "restart":
        object_fields(value["details"],("last_snapshot_id","last_snapshot_sequence"),p)
        string(value["details"]["last_snapshot_id"],p)
        integer(value["details"]["last_snapshot_sequence"],p,1)
    elif value["kind"] == "coach_review":
        object_fields(value["details"],("message","evidence_snapshot_ids","evidence_event_ids"),p)
        string(value["details"]["message"],p)
        strings(value["details"]["evidence_snapshot_ids"],p)
        strings(value["details"]["evidence_event_ids"],p)
    else:
        object_fields(value["details"],("message",),p)
        string(value["details"]["message"],p)
    return detached(value)


def validate_event_sequence(events, instrument):
    seen = set()
    previous = None
    for event in events:
        e = validate_record_event(event,instrument)
        require(e["event_id"] not in seen,"events","duplicate event")
        if previous is not None:
            require(e["session_id"] == previous["session_id"] and e["sequence"] > previous["sequence"]
                    and utc(e["available_at_utc"],"events") >= utc(previous["available_at_utc"],"events"),
                    "events","nonmonotonic publication")
        require(e["related_event_id"] is None or e["related_event_id"] in seen,"events","future/missing reference")
        if e["kind"] == "coach_review":
            require(set(e["details"]["evidence_event_ids"]) <= seen,"events","future/missing coaching evidence")
        seen.add(e["event_id"])
        previous = e
