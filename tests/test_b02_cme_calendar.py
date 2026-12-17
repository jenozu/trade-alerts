"""B02 CAL01-CAL12 synthetic calendar regressions (Trade Brain PR4 @ 96b2757f).

Synthetic fixtures only. No provider data, no permission activation.
"""
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from src import cme_calendar as cal
from src.cme_calendar import (Approval, CalendarError, ReviewedCalendar, aggregate_clipped,
                              classify_gaps, effective_bucket, exchange_trade_date, expected_minutes,
                              merge_intervals, minutes, no_matching_intervals, parse_observations,
                              strategy_trading_date)
from src.live_contracts import is_scheduled_trading_minute

UTC = timezone.utc
ROOT = Path(__file__).resolve().parents[1]
M = timedelta(minutes=1)


def u(text):
    return datetime.fromisoformat(text)


def iv(name):
    a, b = cal.CANDIDATES[name]
    return u(a), u(b)


BY_DATE = parse_observations()
DERIVED = no_matching_intervals(BY_DATE)


def rows(start, end, *, skip=()):
    """Deterministic synthetic 1m rows on the quarter-tick grid (fixture values)."""
    out, t, i = [], start, 0
    while t < end:
        if t not in skip:
            p = 21000 + (i % 8) * 0.25
            out.append(dict(open_utc=t.isoformat(), open=p, high=p + 0.5, low=p - 0.25, close=p + 0.25, volume=10))
        t += M; i += 1
    return out


# CAL01 ---------------------------------------------------------------------
def test_cal01_all_cells_parse_deduplicate_without_conflict():
    assert len(cal.OBSERVATIONS) == 24
    assert len({(e, c) for e, c, _, _ in cal.OBSERVATIONS}) == 24
    assert len(BY_DATE) == 18                                  # 6 repeated observations collapse
    assert len({e for e, _, _, _ in cal.OBSERVATIONS}) == 8


@pytest.mark.parametrize("mutate,reason", [
    (lambda o: o + (("E9", "G6", "2026-11-27", (("12:30", "C", None),)),), "conflicting"),
    (lambda o: (("E2", "G6", "2026-11-25", (("16:00", "X", None),)),) + o[1:], "unknown state"),
    (lambda o: (("E2", "G6", "2026-11-25", (("17:00", "O", None),)),) + o[1:], "missing trade date"),
])
def test_cal01_conflict_unknown_state_or_missing_transition_fails_closed(mutate, reason):
    with pytest.raises(CalendarError, match=reason):
        parse_observations(mutate(cal.OBSERVATIONS))


def test_cal01_product_mismatch_and_blank_only_window_authorise_nothing():
    with pytest.raises(CalendarError, match="product"):
        parse_observations(product=("Equities", "Nasdaq", "CME", "NQ", "E-mini", "Futures"))
    blank_only = parse_observations(tuple(o for o in cal.OBSERVATIONS if o[2] in ("2026-12-25", "2026-12-26")))
    assert no_matching_intervals(blank_only) == []
    # A closure that is never explicitly reopened is not an interval.
    unreopened = parse_observations(tuple(o for o in cal.OBSERVATIONS if o[2] <= "2026-12-26" and o[2] >= "2026-12-24"))
    assert no_matching_intervals(unreopened) == []


def test_cal01_derived_intervals_exactly_match_coordinator_candidates():
    for name in ("thanksgiving", "black_friday", "christmas", "new_year"):
        assert iv(name) in DERIVED
    assert [minutes(iv(n)) for n in ("thanksgiving", "black_friday", "christmas", "new_year")] == [300, 3165, 4605, 4380]


# CAL02 ---------------------------------------------------------------------
@pytest.mark.parametrize("open_utc", ["2026-12-14T23:00:00+00:00", "2026-07-13T22:00:00+00:00"])
def test_cal02_regular_winter_and_summer_session_has_1380_minutes(open_utc):
    start = u(open_utc)
    assert len(expected_minutes(start, start + timedelta(hours=24))) == 1380


def test_cal02_preopen_is_not_matching_weekday_and_sunday():
    # Weekday 16:45 CT preopen (22:45Z winter) and Sunday 16:00 CT preopen (22:00Z).
    assert not is_scheduled_trading_minute(u("2026-12-15T22:45:00+00:00"))
    assert not is_scheduled_trading_minute(u("2026-12-13T22:00:00+00:00"))
    assert is_scheduled_trading_minute(u("2026-12-13T23:00:00+00:00"))
    for lo, hi in DERIVED:
        if minutes((lo, hi)) == 60:
            assert not any(is_scheduled_trading_minute(t) for t in (lo, lo + timedelta(minutes=45)))


# CAL03 ---------------------------------------------------------------------
def test_cal03_thanksgiving_boundaries_and_trade_dates():
    lo, hi = iv("thanksgiving")
    approved = [(lo, hi)]
    assert u("2026-11-26T17:59:00+00:00") in expected_minutes(u("2026-11-26T17:59:00+00:00"), lo, approved)
    assert expected_minutes(lo, lo + M, approved) == []                     # 18:00Z not expected
    assert expected_minutes(hi, hi + M, approved) == [hi]                    # 23:00Z expected
    # Without approval the interval is ordinary expected time (zero new permissions).
    assert expected_minutes(lo, lo + M) == [lo]
    # Entire interruption is PREOPEN, not CLOSED.
    assert [t.state for t in BY_DATE[date(2026, 11, 26)]] == ["PREOPEN", "OPEN"]
    nov25_open = u("2026-11-25T23:00:00+00:00"); nov26_open = hi
    assert exchange_trade_date(BY_DATE, nov25_open) == exchange_trade_date(BY_DATE, nov26_open) == date(2026, 11, 27)
    # Separate strategy session anchors are preserved.
    assert strategy_trading_date(nov25_open) == date(2026, 11, 26)
    assert strategy_trading_date(nov26_open) == date(2026, 11, 27)


# CAL04-CAL06 -----------------------------------------------------------------
def test_cal04_black_friday():
    lo, hi = iv("black_friday")
    assert (lo, hi) == (u("2026-11-27T18:15:00+00:00"), u("2026-11-29T23:00:00+00:00")) and minutes((lo, hi)) == 3165
    sunday = BY_DATE[date(2026, 11, 29)]
    assert (sunday[0].state, sunday[0].at) == ("PREOPEN", u("2026-11-29T22:00:00+00:00"))
    assert expected_minutes(hi, hi + M, [(lo, hi)]) == [hi]


def test_cal05_christmas():
    lo, hi = iv("christmas")
    assert minutes((lo, hi)) == 4605
    approved = [(lo, hi)]
    closed_days = expected_minutes(u("2026-12-25T00:00:00+00:00"), u("2026-12-27T00:00:00+00:00"), approved)
    assert closed_days == []                                                # no Dec 25/26 buckets
    assert BY_DATE[date(2026, 12, 27)][0].at == u("2026-12-27T22:00:00+00:00")
    assert expected_minutes(hi, hi + M, approved) == [hi]
    assert expected_minutes(lo, lo + M, approved) == []                     # first nonmatching minute excluded
    assert expected_minutes(lo - M, lo, approved) == [lo - M]


def test_cal06_new_year():
    lo, hi = iv("new_year")
    assert minutes((lo, hi)) == 4380
    # Dec 31 session itself is regular length.
    assert len(expected_minutes(u("2026-12-30T23:00:00+00:00"), lo, [(lo, hi)])) == 1380
    assert expected_minutes(u("2027-01-01T00:00:00+00:00"), u("2027-01-03T00:00:00+00:00"), [(lo, hi)]) == []
    jan3 = BY_DATE[date(2027, 1, 3)]
    assert [(t.state, t.at) for t in jan3] == [("PREOPEN", u("2027-01-03T22:00:00+00:00")), ("OPEN", hi)]


# CAL07 ---------------------------------------------------------------------
@pytest.mark.parametrize("segment_end,final,inputs,count", [
    ("2026-11-26T18:00:00+00:00", ("2026-11-26T15:00:00+00:00", "2026-11-26T18:00:00+00:00"), 180, 5),
    ("2026-11-27T18:15:00+00:00", ("2026-11-27T15:00:00+00:00", "2026-11-27T18:15:00+00:00"), 195, 5),
    ("2026-12-24T18:15:00+00:00", ("2026-12-24T15:00:00+00:00", "2026-12-24T18:15:00+00:00"), 195, 5),
    ("2026-12-31T22:00:00+00:00", ("2026-12-31T19:00:00+00:00", "2026-12-31T22:00:00+00:00"), 180, 6),
])
def test_cal07_segment_counts_and_final_4h_bucket(segment_end, final, inputs, count):
    end = u(segment_end)
    closures = [i for i in DERIVED if i[0] == end]
    assert closures, "segment end must be an evidence-derived interruption"
    start = end.astimezone(cal.SESSION_TZ).replace(hour=18, minute=0) - timedelta(days=1)
    start = start.astimezone(UTC)
    data = rows(start, end)
    bars = aggregate_clipped(data, "4h", closures, cutoff=end)
    assert len(bars) == count
    assert (bars[-1]["open_utc"], bars[-1]["close_utc"]) == tuple(u(x).isoformat() for x in final)
    assert bars[-1]["minutes"] == inputs


def test_cal07_1315_close_truncates_lower_frames_without_new_buckets():
    lo, hi = iv("black_friday")
    closures = [(lo, hi)]
    for tf, expected in (("1h", "2026-11-27T18:00:00+00:00"), ("30m", "2026-11-27T18:00:00+00:00"),
                         ("15m", "2026-11-27T18:00:00+00:00"), ("5m", "2026-11-27T18:10:00+00:00"),
                         ("1m", "2026-11-27T18:14:00+00:00")):
        bounds = effective_bucket(tf, lo - M, closures)
        assert bounds == (u(expected), lo), tf
    assert effective_bucket("1h", lo, closures) is None                       # nothing inside the closure
    # 13:00 ET close: ordinary smaller frames end exactly at 13:00; no new 13:00 bucket.
    t_lo, t_hi = iv("thanksgiving")
    assert effective_bucket("1h", t_lo - M, [(t_lo, t_hi)]) == (t_lo - timedelta(hours=1), t_lo)


def test_cal07_as_of_and_missing_minutes_withhold_shortened_candle():
    lo, hi = iv("black_friday")
    start = u("2026-11-27T15:00:00+00:00")
    data = rows(start, lo)
    assert aggregate_clipped(data, "4h", [(lo, hi)], cutoff=lo - M) == []      # just before close: not complete
    assert len(aggregate_clipped(data, "4h", [(lo, hi)], cutoff=lo)) == 1      # at close: complete
    last_missing = rows(start, lo, skip={lo - M})
    interior_missing = rows(start, lo, skip={start + timedelta(minutes=90)})
    assert aggregate_clipped(last_missing, "4h", [(lo, hi)], cutoff=hi) == []
    assert aggregate_clipped(interior_missing, "4h", [(lo, hi)], cutoff=hi) == []
    bar = aggregate_clipped(data, "4h", [(lo, hi)], cutoff=lo)[0]
    assert bar["volume"] == 10 * 195 and bar["close"] == data[-1]["close"]   # observed rows only
    with pytest.raises(CalendarError):
        aggregate_clipped(rows(lo, lo + M), "4h", [(lo, hi)], cutoff=hi)      # no fabricated rows inside


# CAL08 ---------------------------------------------------------------------
@pytest.mark.parametrize("sunday,before,after", [
    ("2026-11-01", "2026-10-30T21:00:00+00:00", "2026-11-01T23:00:00+00:00"),   # fall back
    ("2027-03-14", "2027-03-12T22:00:00+00:00", "2027-03-14T22:00:00+00:00"),   # spring forward
])
def test_cal08_dst_weekends(sunday, before, after):
    friday_close, sunday_open = u(before), u(after)
    assert not is_scheduled_trading_minute(friday_close) and is_scheduled_trading_minute(friday_close - M)
    assert is_scheduled_trading_minute(sunday_open) and not is_scheduled_trading_minute(sunday_open - M)
    session = expected_minutes(sunday_open, sunday_open + timedelta(hours=24))
    assert len(session) == 1380 and len(set(session)) == 1380                 # 23h, no duplicates
    week = expected_minutes(friday_close - timedelta(hours=23), sunday_open + timedelta(hours=23))
    assert len(week) == len(set(week)) and all(b - a >= M for a, b in zip(week, week[1:]))
    assert sunday_open.astimezone(cal.SESSION_TZ).hour == 18                 # local anchor unchanged


# CAL09 ---------------------------------------------------------------------
def test_cal09_merge_dedupe_and_reject_partial_overlap_or_unexplained_omissions():
    a = iv("black_friday")
    assert merge_intervals([a, a, (a[0], a[0] + timedelta(hours=1))]) == [a]
    assert classify_gaps([a], [a]) == []
    open_overlap = (a[0] - M, a[1])
    assert classify_gaps([open_overlap], [a]) == [open_overlap]               # overlaps OPEN time
    before = (a[0] - timedelta(hours=2), a[0] - timedelta(hours=2) + M)
    after = (a[1] + M, a[1] + 2 * M)
    assert classify_gaps([before, after], [a]) == [before, after]


def approval(**kw):
    base = dict(contract_id="CON.F.US.MNQ.H27", scope="historical_seed", intervals=(iv("thanksgiving"),),
                approved_by="owner", approved_on=date(2026, 12, 17),
                valid_until=u("2027-03-01T00:00:00+00:00"))
    base.update(kw)
    return Approval(**base)


def test_cal09_wrong_contract_scope_expired_or_unsupported_grants_nothing():
    at = u("2026-12-17T12:00:00+00:00")
    gate = ReviewedCalendar(enabled=True, approvals=(approval(),))
    assert gate.permitted_closures("CON.F.US.MNQ.H27", "historical_seed", at) == (iv("thanksgiving"),)
    assert gate.permitted_closures("CON.F.US.MNQ.Z26", "historical_seed", at) == ()
    assert gate.permitted_closures("CON.F.US.MNQ.H27", "live", at) == ()      # separate scopes
    assert gate.permitted_closures("CON.F.US.MNQ.H27", "historical_seed", u("2027-03-01T00:00:00+00:00")) == ()
    unsupported = ReviewedCalendar(enabled=True, approvals=(approval(intervals=(
        iv("thanksgiving"), (u("2026-11-26T17:00:00+00:00"), u("2026-11-26T23:00:00+00:00")))),))
    assert unsupported.permitted_closures("CON.F.US.MNQ.H27", "historical_seed", at) == ()
    future = ReviewedCalendar(enabled=True, approvals=(approval(scope="live", intervals=(iv("christmas"),)),))
    assert future.permitted_closures("CON.F.US.MNQ.H27", "live", at) == ()     # revalidation required
    with pytest.raises(CalendarError):
        gate.permitted_closures("CON.F.US.MNQ.H27", "both", at)


# CAL10 ---------------------------------------------------------------------
def test_cal10_shipped_configuration_is_disabled_and_a05_defaults_unchanged():
    at = u("2026-11-26T20:00:00+00:00")
    assert cal.PROPOSED.enabled is False and cal.PROPOSED.approvals == ()
    assert cal.PROPOSED.unexplained_omission_allowance == 0 and cal.PROPOSED.atr_only_exception_enabled is False
    for scope in cal.SCOPES:
        assert cal.PROPOSED.permitted_closures("CON.F.US.MNQ.H27", scope, at) == ()
    # Enabling a 59-minute ATR-only exception or omission allowance revokes everything.
    for kw in (dict(atr_only_exception_enabled=True), dict(unexplained_omission_allowance=1)):
        gate = ReviewedCalendar(enabled=True, approvals=(approval(),), **kw)
        assert gate.permitted_closures("CON.F.US.MNQ.H27", "historical_seed", at) == ()
    # Existing accepted A05 configuration files are untouched by B02.
    seed = json.loads((ROOT / "config/live_seed_closures.MNQH27.json").read_text(encoding="utf-8"))
    regular = json.loads((ROOT / "config/live_approved_closures.2026-12-14_to_2026-12-23.json").read_text(encoding="utf-8"))
    assert "christmas" not in json.dumps(seed).lower() and "2026-12-24" not in json.dumps(regular)


# CAL11 ---------------------------------------------------------------------
def test_cal11_unapproved_holiday_gap_keeps_runtime_fail_closed():
    """Holiday-truncated data without an approved closure cannot aggregate, so
    independent context/SNR for it stays unavailable (no fabricated candles)."""
    from src.live_first_runtime import aggregate
    from src.live_first_sources import inst
    lo, hi = iv("thanksgiving")
    def candle(t):
        p = 21000.0
        return dict(instrument=inst(), timeframe="1m", open_utc=t.isoformat(), close_utc=(t + M).isoformat(),
                    available_at_utc=(t + M).isoformat(), received_at_utc=(t + M).isoformat(), completed=True,
                    open=p, high=p + 0.5, low=p - 0.25, close=p + 0.25, volume=10)
    data = [candle(lo - 2 * M), candle(lo - M), candle(hi), candle(hi + M)]
    with pytest.raises(ValueError, match="unclassified_base_gap"):
        aggregate(data, None, inst(), (hi + 2 * M).isoformat(), approved=())


# CAL12 ---------------------------------------------------------------------
def test_cal12_expired_or_unverified_calendar_requires_fresh_reapproval():
    expired = ReviewedCalendar(enabled=True, approvals=(approval(valid_until=u("2026-12-01T00:00:00+00:00")),))
    assert expired.permitted_closures("CON.F.US.MNQ.H27", "historical_seed", u("2026-12-17T00:00:00+00:00")) == ()
    tampered = list(cal.OBSERVATIONS)
    tampered[1] = ("E2", "H6", "2026-11-26", (("12:00", "C", None), ("17:00", "O", "2026-11-27")))
    tampered.append(("E2b", "H6", "2026-11-26", (("12:00", "P", "2026-11-27"), ("17:00", "O", "2026-11-27"))))
    with pytest.raises(CalendarError):
        ReviewedCalendar(enabled=True, evidence=parse_observations(tuple(tampered)))
    revalidated = ReviewedCalendar(enabled=True, approvals=(approval(scope="live", intervals=(iv("christmas"),),
                                                                     revalidated=True),))
    assert revalidated.permitted_closures("CON.F.US.MNQ.H27", "live", u("2026-12-17T00:00:00+00:00")) == (iv("christmas"),)


def test_cal07_interruption_splits_nominal_bucket_on_both_sides():
    start=u("2026-12-15T14:00:00+00:00")
    lo=start+timedelta(minutes=15); hi=start+timedelta(minutes=30)
    end=start+timedelta(hours=1)
    assert effective_bucket("1h",lo-M,[(lo,hi)])==(start,lo)
    assert effective_bucket("1h",lo,[(lo,hi)]) is None
    assert effective_bucket("1h",hi,[(lo,hi)])==(hi,end)
    data=rows(start,lo)+rows(hi,end)
    bars=aggregate_clipped(data,"1h",[(lo,hi)],cutoff=end)
    assert [b["minutes"] for b in bars]==[15,30]


def test_cal12_missing_or_future_approval_cannot_authorize_closure():
    at=u("2026-12-17T12:00:00+00:00")
    for a in (approval(approved_by=""),approval(approved_on=date(2026,12,18)),
              approval(valid_until=datetime(2027,3,1))):
        gate=ReviewedCalendar(enabled=True,approvals=(a,))
        assert gate.permitted_closures("CON.F.US.MNQ.H27","historical_seed",at)==()
