"""B02: reviewed CME MNQ holiday calendar evidence and permission gate (synthetic only).

Source: Trade Brain PR4 @ 96b2757ff7a977439ec4c6b1588b06bd8767b4f8,
"B02 CME MNQ Calendar Verification" (coordinator accepted as EVIDENCE, not as
permission). This module:

* transcribes the 24 owner-supplied CME export observations (8 files, 18 unique
  CT calendar dates) and parses them fail-closed (CAL01);
* derives half-open [start, end) UTC no-matching intervals only from explicit
  CLOSED/PREOPEN -> OPEN transitions (blank dates never authorise anything);
* models regular sessions, DST, exchange trade dates and holiday-clipped
  ("shortened") candles for synthetic verification (CAL02-CAL08);
* gates every closure behind an explicit, contract-bound, scope-bound, dated
  owner approval (CAL09-CAL12). Nothing is approved here: the shipped
  configuration is disabled and grants zero permissions, historical and live
  scopes are separate, and the A05 59-minute ATR-only exception stays off.

Production activation requires separate owner approval, exact contract binding
and schedule revalidation (Christmas/New Year are future schedules). The
runtime aggregation path does not consult this module. The unified practice
source (unified.market_data) asks ReviewedCalendar for live-scope closures,
which exist only after the owner's typed approval at launch.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from src.live_contracts import (TIMEFRAMES, SESSION_TZ, is_scheduled_trading_minute,
                                session_bucket)

UTC = timezone.utc
CT = ZoneInfo("America/Chicago")
MINUTE = timedelta(minutes=1)
EVIDENCE_COMMIT = "96b2757ff7a977439ec4c6b1588b06bd8767b4f8"
STATES = {"C": "CLOSED", "P": "PREOPEN", "O": "OPEN"}
PRODUCT = ("Equities", "Nasdaq", "CME", "MNQ", "Micro E-mini Nasdaq-100 Index Futures", "Futures")
SCOPES = ("historical_seed", "live")


class CalendarError(ValueError):
    """Calendar evidence or approval cannot be used (fail closed)."""


def _d(text):
    return date.fromisoformat(text)


# (export, cell, CT calendar date, transitions "HH:MM STATE [trade date]").
# An empty tuple is a blank cell: no listed transition, NOT proof of a closure.
OBSERVATIONS = (
    ("E2", "G6", "2026-11-25", (("16:00", "C", None), ("16:45", "P", "2026-11-27"), ("17:00", "O", "2026-11-27"))),
    ("E2", "H6", "2026-11-26", (("12:00", "P", "2026-11-27"), ("17:00", "O", "2026-11-27"))),
    ("E2", "I6", "2026-11-27", (("12:15", "C", None),)),
    ("E3", "G6", "2026-11-27", (("12:15", "C", None),)),
    ("E3", "H6", "2026-11-28", ()),
    ("E3", "I6", "2026-11-29", (("16:00", "P", "2026-11-30"), ("17:00", "O", "2026-11-30"))),
    ("E0", "G6", "2026-12-15", (("16:00", "C", None), ("16:45", "P", "2026-12-16"), ("17:00", "O", "2026-12-16"))),
    ("E0", "H6", "2026-12-16", (("16:00", "C", None), ("16:45", "P", "2026-12-17"), ("17:00", "O", "2026-12-17"))),
    ("E0", "I6", "2026-12-17", (("16:00", "C", None), ("16:45", "P", "2026-12-18"), ("17:00", "O", "2026-12-18"))),
    ("E5", "G6", "2026-12-23", (("16:00", "C", None), ("16:45", "P", "2026-12-24"), ("17:00", "O", "2026-12-24"))),
    ("E4", "G6", "2026-12-24", (("12:15", "C", None),)),
    ("E5", "H6", "2026-12-24", (("12:15", "C", None),)),
    ("E1", "G6", "2026-12-25", ()),
    ("E4", "H6", "2026-12-25", ()),
    ("E5", "I6", "2026-12-25", ()),
    ("E1", "H6", "2026-12-26", ()),
    ("E4", "I6", "2026-12-26", ()),
    ("E1", "I6", "2026-12-27", (("16:00", "P", "2026-12-28"), ("17:00", "O", "2026-12-28"))),
    ("E6", "G6", "2026-12-30", (("16:00", "C", None), ("16:45", "P", "2026-12-31"), ("17:00", "O", "2026-12-31"))),
    ("E6", "H6", "2026-12-31", (("16:00", "C", None),)),
    ("E6", "I6", "2027-01-01", ()),
    ("E7", "G6", "2027-01-01", ()),
    ("E7", "H6", "2027-01-02", ()),
    ("E7", "I6", "2027-01-03", (("16:00", "P", "2027-01-04"), ("17:00", "O", "2027-01-04"))),
)

# Coordinator-verified candidates (Trade Brain checklist, 2026-12-16). Evidence only.
CANDIDATES = {
    "thanksgiving": ("2026-11-26T18:00:00+00:00", "2026-11-26T23:00:00+00:00"),
    "black_friday": ("2026-11-27T18:15:00+00:00", "2026-11-29T23:00:00+00:00"),
    "christmas": ("2026-12-24T18:15:00+00:00", "2026-12-27T23:00:00+00:00"),
    "new_year": ("2026-12-31T22:00:00+00:00", "2027-01-03T23:00:00+00:00"),
}
FUTURE_REVALIDATION_REQUIRED = frozenset({"christmas", "new_year"})


@dataclass(frozen=True)
class Transition:
    at: datetime          # UTC instant
    state: str            # CLOSED / PREOPEN / OPEN
    trade_date: date | None


def parse_observations(observations=OBSERVATIONS, *, product=PRODUCT):
    """CAL01: {CT date: transitions}. Exact duplicates collapse; any conflicting
    duplicate, unknown state, wrong product or malformed transition fails closed."""
    if tuple(product) != PRODUCT:
        raise CalendarError("product mismatch")
    by_date = {}
    for export, cell, day, transitions in observations:
        parsed = []
        for hhmm, code, trade in transitions:
            if code not in STATES:
                raise CalendarError(f"unknown state {code!r} in {export}:{cell}")
            if STATES[code] in ("PREOPEN", "OPEN") and trade is None:
                raise CalendarError(f"missing trade date in {export}:{cell}")
            local = datetime.combine(_d(day), time.fromisoformat(hhmm), CT)
            parsed.append(Transition(local.astimezone(UTC), STATES[code], _d(trade) if trade else None))
        if [t.at for t in parsed] != sorted(t.at for t in parsed):
            raise CalendarError(f"unordered transitions in {export}:{cell}")
        key = _d(day)
        if key in by_date and by_date[key] != tuple(parsed):
            raise CalendarError(f"conflicting observations for {day}")
        by_date[key] = tuple(parsed)
    return by_date


def no_matching_intervals(by_date):
    """Half-open UTC intervals with no matching, derived ONLY from an explicit
    non-OPEN transition followed by an explicit OPEN transition, across a
    contiguous run of observed dates. Blank dates inside a bounded run are
    covered; an interval that is not explicitly reopened is never returned."""
    days = sorted(by_date)
    out, start, previous = [], None, None
    for day in days:
        if previous is not None and day - previous != timedelta(days=1):
            start = None  # unobserved dates break the chain: no extrapolation
        for t in by_date[day]:
            if t.state == "OPEN":
                if start is not None:
                    out.append((start, t.at))
                start = None
            elif start is None:
                start = t.at
        previous = day
    return out


def merge_intervals(intervals):
    """CAL09: merge/dedupe half-open intervals without double counting."""
    merged = []
    for lo, hi in sorted(intervals):
        if lo >= hi:
            raise CalendarError("empty or inverted interval")
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return merged


def minutes(interval):
    lo, hi = interval
    return int((hi - lo) / MINUTE)


def exchange_trade_date(by_date, instant):
    """Exchange trade date of the most recent explicit PREOPEN/OPEN transition at
    or before instant (CME labels), distinct from the calendar date and from the
    strategy session identifier. None when not established by evidence."""
    label = None
    for day in sorted(by_date):
        for t in by_date[day]:
            if t.at <= instant and t.trade_date is not None:
                label = t.trade_date
    return label


def strategy_trading_date(instant):
    """Existing 18:00 ET anchored strategy session date (unchanged semantics)."""
    local = instant.astimezone(SESSION_TZ)
    return local.date() + timedelta(days=local.hour >= 18)


def expected_minutes(start, end, closures=()):
    """Scheduled regular minutes in [start, end) minus approved no-matching time."""
    out, t = [], start
    while t < end:
        if is_scheduled_trading_minute(t) and not any(lo <= t < hi for lo, hi in closures):
            out.append(t)
        t += MINUTE
    return out


def effective_bucket(timeframe, instant, closures):
    """(open, effective close) of the session bucket containing instant, clipped
    at the first approved no-matching interval (min(nominal end, segment end)),
    or None for an instant inside a closure or the regular halt. Local anchors are
    kept; nothing is carried across an interruption; no empty buckets."""
    if any(lo <= instant < hi for lo, hi in closures):
        return None
    bounds = session_bucket(timeframe, instant)
    if bounds is None:
        return None
    start, end = bounds
    for lo, hi in closures:
        if start < hi <= instant:
            start = hi
        if instant < lo < end:
            end = lo
    return start, end


def aggregate_clipped(rows, timeframe, closures, cutoff):
    """CAL07: complete holiday-clipped candles from 1m rows. A bucket completes only
    after its effective close and with every expected minute present; missing last
    or interior minutes withhold it. OHLCV only from observed rows."""
    groups = {}
    for r in rows:
        t = datetime.fromisoformat(r["open_utc"])
        bounds = effective_bucket(timeframe, t, closures)
        if bounds is None:
            raise CalendarError("row inside a no-matching interval")
        groups.setdefault(bounds, []).append(r)
    out = []
    for (start, end), group in sorted(groups.items()):
        expected = [start + i * MINUTE for i in range(int((end - start) / MINUTE))]
        observed = [datetime.fromisoformat(r["open_utc"]) for r in group]
        if cutoff < end or observed != expected:
            continue
        out.append(dict(timeframe=timeframe, open_utc=start.isoformat(), close_utc=end.isoformat(),
                        open=group[0]["open"], high=max(r["high"] for r in group),
                        low=min(r["low"] for r in group), close=group[-1]["close"],
                        volume=sum(r["volume"] for r in group), minutes=len(group)))
    return out


@dataclass(frozen=True)
class Approval:
    """An explicit owner approval. None exists in this repository."""
    contract_id: str
    scope: str                       # "historical_seed" or "live" (never both)
    intervals: tuple                 # exact (start, end) UTC datetimes
    approved_by: str
    approved_on: date
    valid_until: datetime            # schedule revalidation horizon
    revalidated: bool = False        # required for future (Christmas/New Year) schedules


@dataclass
class ReviewedCalendar:
    """Gate between calendar evidence and runtime permissions. Disabled by default."""
    enabled: bool = False
    approvals: tuple = ()
    evidence: dict = field(default_factory=lambda: parse_observations())
    unexplained_omission_allowance: int = 0
    atr_only_exception_enabled: bool = False

    def permitted_closures(self, contract_id, scope, at):
        """Approved no-matching intervals for exactly this contract and scope at
        instant `at`. Disabled, unknown, expired, unrevalidated, unsupported or
        unapproved intervals grant ZERO permissions (CAL09/CAL12)."""
        if scope not in SCOPES:
            raise CalendarError("unknown permission scope")
        if not self.enabled or self.unexplained_omission_allowance or self.atr_only_exception_enabled:
            return ()
        if not isinstance(at,datetime) or at.tzinfo is None or at.utcoffset() is None:
            return ()
        # The approval date is a UTC calendar date (not an exact activation
        # instant); no retroactive authorization before that date.
        at=at.astimezone(UTC)
        supported = set(no_matching_intervals(self.evidence))
        future = {(datetime.fromisoformat(a), datetime.fromisoformat(b))
                  for k, (a, b) in CANDIDATES.items() if k in FUTURE_REVALIDATION_REQUIRED}
        granted = []
        for approval in self.approvals:
            if approval.contract_id != contract_id or approval.scope != scope:
                continue
            if (not isinstance(approval.approved_by,str) or not approval.approved_by.strip()
                    or type(approval.approved_on) is not date or approval.approved_on>at.date()
                    or not isinstance(approval.valid_until,datetime)
                    or approval.valid_until.tzinfo is None or approval.valid_until.utcoffset() is None
                    or at>=approval.valid_until):
                continue
            for interval in approval.intervals:
                if interval not in supported:
                    return ()  # one unsupported interval invalidates the whole approval set
                if interval in future and not approval.revalidated:
                    return ()
                granted.append(interval)
        return tuple(merge_intervals(granted)) if granted else ()


# Shipped configuration: evidence only, nothing enabled or approved.
PROPOSED = ReviewedCalendar(enabled=False, approvals=())


def classify_gaps(gaps, permitted):
    """CAL09: every observed gap must be entirely inside one permitted interval;
    otherwise it is unexplained (reject). Partial overlap with OPEN time is rejected."""
    unexplained = []
    for lo, hi in gaps:
        if not any(a <= lo and hi <= b for a, b in permitted):
            unexplained.append((lo, hi))
    return unexplained


__all__ = [n for n in dir() if not n.startswith("_")]
assert set(TIMEFRAMES) >= {"1m", "5m", "15m", "30m", "1h", "4h"}
