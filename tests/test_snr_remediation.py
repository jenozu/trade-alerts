"""Signed SNR remediation: CME session-aligned 4h candles and the same-contract
pre-observation ATR seed. Synthetic and mocked data only; no network."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from src.live_contracts import (ContractError, TIMEFRAMES, candle_close, session_bucket,
    session_buckets_between, session_open_at_or_after, session_open_days_before,
    validate_candle, validate_snr, validate_candle_series, SNR_VERSION)
from src.live_first_runtime import Orchestrator, aggregate, seed_inputs, runtime_snr
from src.live_first_sources import MockREST, MockHub, history as mock_history, START as MOCK_START, FIRST
from src.live_projectx import ConnectionManager, FeedError, build_snr_seed, NATIVE_UNITS
from src.signed_snr import calculate_signed_snr, build_multitimeframe_signed_snr

UTC = timezone.utc
ET = ZoneInfo("America/New_York")
M = timedelta(minutes=1)
CID = "CON.F.US.MNQ.Z26"


def et(*a):
    return datetime(*a, tzinfo=ET).astimezone(UTC)


def inst(source="projectx_live"):
    return dict(symbol="MNQ", contract_id=CID, contract_name="MNQZ26", tick_size=.25,
                tick_value=.5, point_multiplier=2, currency="USD", rollover_id=CID,
                data_source=source, metadata_verified=True)


def one_minute(t, p=80000, q=80001, received=None):
    r = received or t + M
    return dict(instrument=inst("projectx_history"), timeframe="1m", open_utc=t.isoformat(),
                close_utc=(t + M).isoformat(), available_at_utc=r.isoformat(),
                received_at_utc=r.isoformat(), completed=True, open=p / 4, close=q / 4,
                high=(max(p, q) + 4) / 4, low=(min(p, q) - 4) / 4, volume=10)


def session_minutes(open_et, sessions=1):
    """Every traded minute (18:00-17:00 ET) of consecutive sessions, with closures."""
    rows, gaps, t, p = [], [], open_et, 80000
    for _ in range(sessions):
        end = t + timedelta(hours=23)
        while t < end:
            q = p + 1 + (len(rows) % 7 - 3)
            rows.append(one_minute(t, p, q)); p = q; t += M
        nxt = session_open_at_or_after(t)
        gaps.append((t.isoformat(), nxt.isoformat())); t = nxt
    return rows, gaps[:-1]


# ---- CME session calendar --------------------------------------------------

@pytest.mark.parametrize("open_et, expected_utc_hours", [
    (et(2026, 12, 14, 18), [23, 3, 7, 11, 15, 19]),   # EST: 18:00 ET = 23:00Z
    (et(2026, 7, 13, 18), [22, 2, 6, 10, 14, 18]),    # EDT: 18:00 ET = 22:00Z
])
def test_4h_buckets_follow_the_session_in_standard_and_daylight_time(open_et, expected_utc_hours):
    b = session_buckets_between("4h", open_et, open_et + timedelta(hours=23))
    assert [s.hour for s, _ in b] == expected_utc_hours
    assert [(e - s) for s, e in b] == [timedelta(hours=4)] * 5 + [timedelta(hours=3)]
    assert b[-1][1].astimezone(ET).hour == 17  # shortened final bucket ends at the close
    assert all(b[i][1] == b[i + 1][0] for i in range(5))


@pytest.mark.parametrize("friday_open, sunday_open", [
    (et(2026, 3, 5, 18), et(2026, 3, 8, 18)),     # spring forward on Sun 2026-03-08 02:00
    (et(2026, 10, 29, 18), et(2026, 11, 1, 18)),  # fall back on Sun 2026-11-01 02:00
])
def test_dst_weekends_keep_wall_clock_boundaries(friday_open, sunday_open):
    for start in (friday_open, sunday_open):
        b = session_buckets_between("4h", start, start + timedelta(hours=23))
        assert [s.astimezone(ET).hour for s, _ in b] == [18, 22, 2, 6, 10, 14]
        assert b[-1][1].astimezone(ET).hour == 17
    assert friday_open.utcoffset() == sunday_open.utcoffset() == timedelta(0)
    assert friday_open.hour != sunday_open.hour  # the UTC anchor moved by one hour


def test_halt_has_no_4h_bucket_and_lower_frames_are_utc_buckets():
    assert session_bucket("4h", et(2026, 12, 15, 17, 30)) is None
    assert session_bucket("4h", et(2026, 12, 15, 16, 59)) == (et(2026, 12, 15, 14), et(2026, 12, 15, 17))
    t = et(2026, 12, 15, 17, 30)
    for tf in ("1m", "5m", "15m", "30m", "1h"):
        start, end = session_bucket(tf, t)
        assert int(start.timestamp()) % (TIMEFRAMES[tf] * 60) == 0 and end - start == timedelta(minutes=TIMEFRAMES[tf])
    assert session_open_at_or_after(et(2026, 12, 15, 9)) == et(2026, 12, 15, 18)
    assert session_open_at_or_after(et(2026, 12, 15, 18)) == et(2026, 12, 15, 18)
    assert session_open_days_before(et(2026, 12, 13, 18), 90) == et(2026, 9, 14, 18)  # across DST


def candle4h(start, end, completed=True, available=None):
    a = available or end
    return dict(instrument=inst("projectx_history"), timeframe="4h", open_utc=start.isoformat(),
                close_utc=end.isoformat(), available_at_utc=a.isoformat(), received_at_utc=a.isoformat(),
                completed=completed, open=100.0, high=101.0, low=99.0, close=100.25, volume=1)


def test_candle_validator_requires_session_aligned_4h_and_shortened_final_bar():
    ok = validate_candle(candle4h(et(2026, 12, 15, 14), et(2026, 12, 15, 17)))
    assert ok["close_utc"] == et(2026, 12, 15, 17).isoformat()
    for start, end in ((et(2026, 12, 15, 14), et(2026, 12, 15, 18)),     # nominal 4h across the close
                       (et(2026, 12, 15, 19), et(2026, 12, 15, 23)),     # legacy UTC 00:00Z bucket
                       (et(2026, 12, 15, 17), et(2026, 12, 15, 21))):    # inside the halt
        with pytest.raises(ContractError):
            validate_candle(candle4h(start, end))
    # Provisional final bar: visible before 17:00 ET only.
    validate_candle(candle4h(et(2026, 12, 15, 14), et(2026, 12, 15, 17), False, et(2026, 12, 15, 16, 30)))
    with pytest.raises(ContractError):
        validate_candle(candle4h(et(2026, 12, 15, 14), et(2026, 12, 15, 17), False, et(2026, 12, 15, 17)))


def reading(open_utc, known, completed=True, history=()):
    return dict(timeframe="4h", value=-2.0, direction="bearish", slope=None, change=None,
                history=list(history), candle_utc=open_utc.isoformat(), available_at_utc=known.isoformat(),
                completed=completed, availability="available", calculation_version=SNR_VERSION)


def test_snr_validator_uses_the_session_close_for_completion_and_history():
    s, e = et(2026, 12, 15, 14), et(2026, 12, 15, 17)
    validate_snr(reading(s, e), e.isoformat())                        # completed at 17:00 ET, not 18:00
    validate_snr(reading(s, e - M, completed=False), (e - M).isoformat())
    with pytest.raises(ContractError):
        validate_snr(reading(s, e - M), (e - M).isoformat())          # completed before its close
    prior = dict(candle_utc=et(2026, 12, 15, 10).isoformat(), available_at_utc=s.isoformat(), value=-1.0)
    validate_snr(reading(s, e, history=[prior, dict(candle_utc=s.isoformat(), available_at_utc=e.isoformat(), value=-2.0)]),
                 e.isoformat())
    with pytest.raises(ContractError):
        early = dict(prior, available_at_utc=(s - M).isoformat())
        validate_snr(reading(s, e, history=[early]), e.isoformat())
    with pytest.raises(ContractError):
        validate_snr(reading(et(2026, 12, 15, 19), et(2026, 12, 15, 23)), et(2026, 12, 15, 23).isoformat())


# ---- Aggregation -------------------------------------------------------------

def test_aggregate_builds_session_4h_with_shortened_final_bar_and_halt_closure():
    rows, gaps = session_minutes(et(2026, 12, 14, 18), sessions=2)
    cutoff = rows[-1]["received_at_utc"]
    frames, previews, closures = aggregate(rows, None, inst(), cutoff, gaps)
    four = frames["4h"]
    assert [datetime.fromisoformat(c["open_utc"]).astimezone(ET).hour for c in four] == [18, 22, 2, 6, 10, 14] * 2
    assert four[5]["close_utc"] == et(2026, 12, 15, 17).isoformat()
    assert four[5]["volume"] == 180 * 10 and four[0]["volume"] == 240 * 10
    final = rows[(23 * 60) - 180:(23 * 60)]
    assert (four[5]["open"], four[5]["close"]) == (final[0]["open"], final[-1]["close"])
    assert four[5]["high"] == max(r["high"] for r in final) and four[5]["low"] == min(r["low"] for r in final)
    assert closures["4h"] == [(et(2026, 12, 15, 17).isoformat(), et(2026, 12, 15, 18).isoformat())]
    # Every 4h candle is exactly its 1m minutes: no duplicates, nothing fabricated.
    assert sum(c["volume"] for c in four) == 10 * len(rows)
    validate_candle_series(four, inst(), "4h", cutoff)


def test_aggregate_missing_minute_excludes_bucket_and_blocks_unless_approved():
    rows, gaps = session_minutes(et(2026, 12, 14, 18))
    hole = next(i for i, r in enumerate(rows) if r["open_utc"] == et(2026, 12, 15, 15).isoformat())
    with pytest.raises(ValueError, match="unclassified_base_gap"):
        aggregate(rows[:hole] + rows[hole + 1:], None, inst(), rows[-1]["received_at_utc"], gaps)
    approved = gaps + [(rows[hole]["open_utc"], rows[hole]["close_utc"])]
    frames, _, closures = aggregate(rows[:hole] + rows[hole + 1:], None, inst(), rows[-1]["received_at_utc"], approved)
    assert [c["open_utc"] for c in frames["4h"]][-1] == et(2026, 12, 15, 10).isoformat()  # partial 14:00 bar dropped
    assert frames["4h"][-1]["close_utc"] == et(2026, 12, 15, 14).isoformat()


def test_provisional_4h_uses_the_shortened_bucket_and_none_in_the_halt():
    rows, gaps = session_minutes(et(2026, 12, 14, 18))
    at = et(2026, 12, 15, 16, 30)
    part = [r for r in rows if datetime.fromisoformat(r["close_utc"]) <= at]
    preview = dict(one_minute(at, received=at + timedelta(seconds=5)), completed=False,
                   available_at_utc=(at + timedelta(seconds=5)).isoformat(), instrument=inst())
    cut = (at + timedelta(seconds=5)).isoformat()
    _, previews, _ = aggregate(part, preview, inst(), cut, gaps)
    p = previews["4h"]
    assert (p["open_utc"], p["close_utc"], p["completed"]) == (et(2026, 12, 15, 14).isoformat(), et(2026, 12, 15, 17).isoformat(), False)
    halted = et(2026, 12, 15, 17, 30)
    _, previews, _ = aggregate(rows, None, inst(), halted.isoformat(), gaps)
    assert previews["4h"] is None


def test_dst_weekend_aggregation_moves_the_utc_anchor():
    fri, _ = session_minutes(et(2026, 10, 29, 18))    # EDT session
    sun, _ = session_minutes(et(2026, 11, 1, 18))     # EST session
    gaps = [(fri[-1]["close_utc"], sun[0]["open_utc"])]
    frames, _, closures = aggregate(fri + sun, None, inst(), sun[-1]["received_at_utc"], gaps)
    hours = [datetime.fromisoformat(c["open_utc"]).hour for c in frames["4h"]]
    assert hours == [22, 2, 6, 10, 14, 18, 23, 3, 7, 11, 15, 19]
    assert closures["4h"] == gaps


# ---- Same-contract ATR seed --------------------------------------------------

def provider_rows(rows):
    return [dict(t=r["open_utc"], o=r["open"], h=r["high"], l=r["low"], c=r["close"], v=r["volume"]) for r in rows]


def native(rows, tf):
    """Independent reference for provider-native bars: explicit ET wall-clock
    boundaries (18,22,2,6,10,14 ET; final bar to 17:00) and epoch buckets."""
    out = {}
    for r in rows:
        t = datetime.fromisoformat(r["open_utc"])
        if tf == "4h":
            loc = t.astimezone(ET)
            opened = loc.replace(hour=18, minute=0) if loc.hour >= 18 else (loc - timedelta(days=1)).replace(hour=18, minute=0)
            h = int((loc.replace(tzinfo=None) - opened.replace(tzinfo=None)).total_seconds() // 3600)
            key = (opened.replace(tzinfo=None) + timedelta(hours=h - h % 4)).replace(tzinfo=ET).astimezone(UTC)
        else:
            n = TIMEFRAMES[tf] * 60
            key = datetime.fromtimestamp(int(t.timestamp()) // n * n, UTC)
        out.setdefault(key, []).append(r)
    return [dict(t=k.isoformat(), o=g[0]["open"], h=max(x["high"] for x in g), l=min(x["low"] for x in g),
                 c=g[-1]["close"], v=sum(x["volume"] for x in g)) for k, g in sorted(out.items())]


def thin_session_rows(open_et, sessions, keep=lambda i: i % 3 != 1):
    rows, _ = session_minutes(open_et, sessions)
    return [r for i, r in enumerate(rows) if keep(i)]   # no-trade minutes are absent


def test_seed_is_built_from_traded_minutes_and_must_match_native_bars():
    start, end = et(2026, 12, 9, 18), et(2026, 12, 13, 18)
    rows, _ = session_minutes(start, 2)  # Thu, Fri trade dates; weekend has no data
    natives = {tf: native(rows, tf) for tf in NATIVE_UNITS}
    received = end + timedelta(minutes=5)
    seed = build_snr_seed(inst(), provider_rows(rows), natives, start, end, received, 500)
    assert seed["end_utc"] == end.isoformat() and set(seed["candles"]) == set(TIMEFRAMES)
    for tf, bars in seed["candles"].items():
        assert all(c["completed"] and c["received_at_utc"] == received.isoformat() for c in bars)
        assert all(datetime.fromisoformat(c["close_utc"]) <= end for c in bars)
        if tf != "1m":
            # one candle per traded bucket (newest 500 kept), none fabricated
            assert [c["open_utc"] for c in bars] == [b["t"] for b in natives[tf]][-500:]
    assert seed["candles"]["4h"][5]["close_utc"] == et(2026, 12, 10, 17).isoformat()
    assert sum(c["volume"] for c in seed["candles"]["4h"]) == 10 * len(rows)
    assert seed["start_utc"] == start.isoformat()
    # A disagreement with the provider's own bars excludes it and everything
    # before it: the seed restarts at the next session open (verified suffix).
    second = et(2026, 12, 10, 18)
    lost = rows[:100] + rows[101:]                       # minute lost in the first session
    for minute_rows, natives_used in ((lost, natives), (rows, None)):
        if natives_used is None:
            natives_used = deepcopy(natives); natives_used["4h"][2]["v"] += 1
        suffix = build_snr_seed(inst(), provider_rows(minute_rows), natives_used, start, end, received, 500)
        assert suffix["start_utc"] == second.isoformat()
        assert all(datetime.fromisoformat(c["open_utc"]) >= second for v in suffix["candles"].values() for c in v)
        assert suffix["candles"]["4h"] == [c for c in seed["candles"]["4h"] if datetime.fromisoformat(c["open_utc"]) >= second]
    # Minute history that does not reach back as far as the native bars: only the
    # covered, matching sessions are used.
    shallow = [r for r in rows if datetime.fromisoformat(r["open_utc"]) >= second]
    assert build_snr_seed(inst(), provider_rows(shallow), natives, start, end, received, 500)["start_utc"] == second.isoformat()
    # A disagreement in the last session leaves nothing verified: refused.
    late = deepcopy(natives); late["4h"][-1]["v"] += 1
    with pytest.raises(FeedError, match="snr_seed_cross_check_failed"):
        build_snr_seed(inst(), provider_rows(rows), late, start, end, received, 500)
    shifted = deepcopy(natives); shifted["4h"] = native(rows, "1h")[::4]
    with pytest.raises(FeedError, match="snr_seed_cross_check_failed"):
        build_snr_seed(inst(), provider_rows(rows), shifted, start, end, received, 500)
    halt_trade = provider_rows(rows) + [dict(t=et(2026, 12, 10, 17, 30).isoformat(), o=20000.0, h=20000.0, l=20000.0, c=20000.0, v=1)]
    assert build_snr_seed(inst(), halt_trade, natives, start, end, received, 500)["start_utc"] == second.isoformat()
    with pytest.raises(FeedError, match="invalid_seed_window"):
        build_snr_seed(inst(), provider_rows(rows), natives, start + timedelta(hours=1), end, received, 500)
    trimmed = build_snr_seed(inst(), provider_rows(rows), natives, start, end, received, 20)
    assert all(len(v) <= 20 for v in trimmed["candles"].values())
    assert trimmed["candles"]["1m"] == seed["candles"]["1m"][-20:] and len(seed["candles"]["1m"]) > 20


def test_simultaneous_omissions_are_never_silently_approved():
    start, end = et(2026, 12, 8, 18), et(2026, 12, 10, 18)
    rows, _ = session_minutes(start, 2)
    received = end + timedelta(minutes=5)
    second = et(2026, 12, 9, 18)
    def seed_without(lo, hi, closures=(), allow=False):
        kept = [r for r in rows if not lo <= datetime.fromisoformat(r["open_utc"]) < hi]
        return build_snr_seed(inst(), provider_rows(kept), {tf: native(kept, tf) for tf in NATIVE_UNITS},
                              start, end, received, 500, closures,
                              allow_historical_atr_omissions=allow)
    full = seed_without(end, end)
    assert full["start_utc"] == start.isoformat()
    assert full["diagnostics"]["unverified_omission_minutes"] == 0
    for duration in (1, 59, 60, 120):
        lo = et(2026, 12, 9, 3)
        hi = lo + duration * M
        assert seed_without(lo, hi)["start_utc"] == second.isoformat()
        opted = seed_without(lo, hi, allow=True)
        assert opted["start_utc"] == (start if duration <= 59 else second).isoformat()
        assert opted["diagnostics"]["historical_atr_only"] == (duration <= 59)
        assert opted["diagnostics"]["unverified_omission_minutes"] == (duration if duration <= 59 else 0)
    # Leading and trailing omissions, including ones absent in BOTH histories.
    assert seed_without(start, start + M)["start_utc"] == second.isoformat()
    with pytest.raises(FeedError, match="snr_seed_cross_check_failed"):
        seed_without(et(2026, 12, 10, 16, 59), end)
    with pytest.raises(FeedError, match="snr_seed_cross_check_failed"):
        seed_without(et(2026, 12, 10, 3), et(2026, 12, 10, 5), allow=True)
    # Supplied holiday candidate cannot grant any permissions.
    early = (et(2026, 12, 9, 13), et(2026, 12, 9, 18))
    candidate = [[early[0].isoformat(), early[1].isoformat()]]
    reviewed = seed_without(*early, closures=candidate)
    assert reviewed["start_utc"] == second.isoformat()
    assert reviewed["diagnostics"]["reviewed_closures"] == 0
    assert reviewed["diagnostics"]["candidate_closures"] == 1
    assert reviewed["diagnostics"]["calendar_policy"] == "regular_schedule_only"
    # The presence of actual bars inside a candidate is not excused or erased.
    assert seed_without(end, end, closures=candidate)["candles"] == full["candles"]
    # Multi-run diagnostics count every retained missing minute and affected bucket.
    missing = {start + 2*M, start + 3*M, start + 10*M}
    kept = [r for r in rows if datetime.fromisoformat(r["open_utc"]) not in missing]
    opted = build_snr_seed(inst(), provider_rows(kept), {tf: native(kept, tf) for tf in NATIVE_UNITS},
                           start, end, received, 500, allow_historical_atr_omissions=True)
    d = opted["diagnostics"]
    assert (d["unverified_omission_runs"], d["unverified_omission_minutes"],
            d["longest_unverified_omission_minutes"]) == (2, 3, 2)
    assert d["affected_buckets"]["1m"] == 3 and d["affected_buckets"]["4h"] == 1


def test_seed_session_boundaries_skip_weekend():
    from src.live_contracts import is_session_open
    for day in (11, 12):
        t = et(2026, 12, day, 18)
        assert not is_session_open(t)
        assert session_open_at_or_after(t) == et(2026, 12, 13, 18)
    assert session_open_days_before(et(2026, 12, 13, 18), 2) == et(2026, 12, 13, 18)


def test_seed_inputs_refuse_gaps_the_adapter_did_not_explain():
    seed, frames, closures, cutoff, obs = seeded_case()
    dropped = deepcopy(seed); del dropped["candles"]["1h"][3]          # a new hole in a seed series
    with pytest.raises(ValueError, match="unexplained_seed_gap"):
        seed_inputs(frames, closures, dropped, inst(), cutoff)
    unlisted = deepcopy(seed); unlisted["explained_gaps"]["4h"] = unlisted["explained_gaps"]["4h"][1:]
    with pytest.raises(ValueError, match="unexplained_seed_gap"):
        seed_inputs(frames, closures, unlisted, inst(), cutoff)
    extra = deepcopy(seed); extra["explained_gaps"]["5m"].append([obs.isoformat(), (obs + M).isoformat()])
    with pytest.raises(ValueError, match="unexplained_seed_gap"):
        seed_inputs(frames, closures, extra, inst(), cutoff)


def seeded_case():
    pre_open, obs = et(2026, 12, 9, 18), et(2026, 12, 13, 18)
    pre, _ = session_minutes(pre_open, 2)                # complete Thu and Fri trade dates
    seed = build_snr_seed(inst(), provider_rows(pre), {tf: native(pre, tf) for tf in NATIVE_UNITS},
                          pre_open, obs, obs, 500)
    live, gaps = session_minutes(obs, 2)
    cutoff = live[-1]["received_at_utc"]
    frames, _, closures = aggregate(live, None, inst(), cutoff, gaps)
    return seed, frames, closures, cutoff, obs


def test_seed_inputs_join_without_overlap_or_duplicates_and_match_one_series():
    seed, frames, closures, cutoff, obs = seeded_case()
    joined, gaps = seed_inputs(frames, closures, seed, inst(), cutoff)
    for tf in TIMEFRAMES:
        opens = [c["open_utc"] for c in joined[tf]]
        assert len(opens) == len(set(opens)) and opens == sorted(opens, key=datetime.fromisoformat)
        assert joined[tf][len(seed["candles"][tf])]["open_utc"] == obs.isoformat()
        validate_candle_series(joined[tf], inst(), tf, cutoff)
    seeded = build_multitimeframe_signed_snr(joined, instrument=inst(), as_of_utc=cutoff,
                                             known_closed_gaps_by_timeframe=gaps)["completed"]
    plain = build_multitimeframe_signed_snr(frames, instrument=inst(), as_of_utc=cutoff,
                                            known_closed_gaps_by_timeframe=closures)["completed"]
    for tf in TIMEFRAMES:
        assert seeded[tf]["availability"] == "available", tf
        # Reference: one continuous same-contract series with every gap explicitly closed.
        series = seed["candles"][tf] + frames[tf]
        every = [(a["close_utc"], b["open_utc"]) for a, b in zip(series, series[1:]) if a["close_utc"] != b["open_utc"]]
        ref = calculate_signed_snr(series, instrument=inst(), timeframe=tf, as_of_utc=cutoff, known_closed_gaps=every)
        assert seeded[tf]["value"] == ref["completed"]["value"]
        assert seeded[tf]["candle_utc"] == frames[tf][-1]["open_utc"]  # latest completed live bar
    # 4h has only 12 live bars: without the seed it is still warming up.
    assert plain["4h"]["availability"] == "warmup" and seeded["4h"]["availability"] == "available"


def test_seed_junction_and_overlap_fail_closed():
    seed, frames, closures, cutoff, obs = seeded_case()
    with pytest.raises(ValueError, match="seed_end_not_session_open"):
        seed_inputs(frames, closures, dict(seed, end_utc=(obs + timedelta(hours=1)).isoformat()), inst(), cutoff)
    overlap = deepcopy(seed); overlap["end_utc"] = et(2026, 12, 10, 18).isoformat()
    with pytest.raises(ValueError, match="seed_overlaps_observation"):
        seed_inputs(frames, closures, overlap, inst(), cutoff)
    with pytest.raises(ValueError, match="invalid_seed"):
        seed_inputs(frames, closures, dict(seed, extra=1), inst(), cutoff)
    with pytest.raises(ValueError, match="invalid_seed"):   # bars before the verified start
        seed_inputs(frames, closures, dict(seed, start_utc=et(2026, 12, 10, 18).isoformat()), inst(), cutoff)
    # Live data that does not start at the seed end leaves the junction unknown: SNR missing.
    late = {tf: v[1:] for tf, v in frames.items()}
    joined, gaps = seed_inputs(late, closures, seed, inst(), cutoff)
    r = build_multitimeframe_signed_snr(joined, instrument=inst(), as_of_utc=cutoff,
                                        known_closed_gaps_by_timeframe=gaps)["completed"]
    assert all(r[tf]["availability"] == "missing" for tf in TIMEFRAMES)
    # A seed for another contract is refused by the candle identity checks.
    other = deepcopy(seed)
    for bars in other["candles"].values():
        for c in bars:
            c["instrument"] = dict(c["instrument"], contract_id="CON.F.US.MNQ.H27", contract_name="MNQH27",
                                   rollover_id="CON.F.US.MNQ.H27")
    with pytest.raises(ContractError):
        seed_inputs(frames, closures, other, inst(), cutoff)


# ---- Feed adapter and runtime --------------------------------------------------

class SeedREST(MockREST):
    def __init__(self, clock, rows, pre, fail=False):
        super().__init__(clock, rows + pre)
        self.pre, self.fail, self.requests = pre, fail, []
    def retrieve_bars(self, *, start_time, end_time, **kw):
        self.requests.append(("1m", start_time, end_time))
        return super().retrieve_bars(start_time=start_time, end_time=end_time)
    def retrieve_native_bars(self, *, contract_id, start_time, end_time, unit, unit_number):
        tf = next(k for k, v in NATIVE_UNITS.items() if v == (unit, unit_number))
        self.requests.append((tf, start_time, end_time))
        if self.fail:
            raise RuntimeError("provider down")
        rows = [r for r in self.pre if start_time <= datetime.fromisoformat(r["t"]) < end_time]
        return native([one_minute(datetime.fromisoformat(r["t"]), int(r["o"] * 4), int(r["c"] * 4)) | dict(
            high=r["h"], low=r["l"], volume=r["v"]) for r in rows], tf)


class SeededMock:
    """Mock ProjectX transport with same-contract history before the roll."""
    def __init__(self, fail=False, seed_days=7):
        rows, self.gaps = mock_history()
        pre_open = session_open_days_before(MOCK_START, seed_days)
        pre = [r for r in provider_rows(session_minutes(pre_open, 5)[0]) if datetime.fromisoformat(r["t"]) < MOCK_START]
        self.now, self.elapsed, self.interrupted = FIRST, 0, False
        self.rest = SeedREST(lambda: self.now, rows, pre, fail)
        self.manager = ConnectionManager(self.rest, hub_factory=lambda token: MockHub(token, self),
            clock=lambda: self.now, monotonic=lambda: self.elapsed, known_closed_gaps=self.gaps,
            minimum_bars=1, rollover_start=dict(contract_id=CID, history_start_utc=MOCK_START.isoformat()),
            snr_seed_days=seed_days)
    def step(self):
        self.now += timedelta(seconds=30); self.elapsed += 30; self.manager.step()
    def view(self):
        return self.manager.view()


def test_feed_fetches_one_seed_ending_at_the_observation_start():
    src = SeededMock()
    src.step()
    v = src.view()
    assert src.manager.diagnostics()["snr_seed"] == "ready" and v["snr_seed"]["end_utc"] == MOCK_START.isoformat()
    assert v["completed"][0]["open_utc"] == MOCK_START.isoformat()       # observation start unchanged
    seed_start = session_open_days_before(MOCK_START, 7)
    assert sorted({r for r in src.rest.requests if r[1] == seed_start}) == sorted(
        [("1m", seed_start, MOCK_START)] + [(tf, seed_start, MOCK_START) for tf in NATIVE_UNITS])
    n = len(src.rest.requests)
    for _ in range(4):
        src.step()
    assert all(r[0] == "1m" and r[1] >= MOCK_START for r in src.rest.requests[n:])  # never refetched
    assert src.view()["snr_seed"] == v["snr_seed"]


def test_seed_failure_never_blocks_the_feed():
    src = SeededMock(fail=True)
    src.step()
    assert src.manager.diagnostics()["snr_seed"] == "unavailable"
    assert src.view()["snr_seed"] is None and src.manager.connection == "connected"


def test_seed_settings_are_explicit_and_rollover_only():
    with pytest.raises(ValueError):
        ConnectionManager(MockREST(lambda: FIRST, []), snr_seed_days=5)
    with pytest.raises(ValueError):   # reviewed closures only with a seed
        ConnectionManager(MockREST(lambda: FIRST, []),
                          snr_seed_closures=[[et(2026, 11, 26, 13).isoformat(), et(2026, 11, 26, 18).isoformat()]])
    with pytest.raises(ValueError):   # closure intervals are validated
        ConnectionManager(MockREST(lambda: FIRST, []), snr_seed_days=5,
                          rollover_start=dict(contract_id=CID, history_start_utc=MOCK_START.isoformat()),
                          snr_seed_closures=[[et(2026, 11, 26, 18).isoformat(), et(2026, 11, 26, 13).isoformat()]])
    with pytest.raises(ValueError):
        ConnectionManager(MockREST(lambda: FIRST, []), snr_seed_days=5, snr_seed_max_bars=14,
                          rollover_start=dict(contract_id=CID, history_start_utc=MOCK_START.isoformat()))


def test_unaligned_rolling_start_moves_forward_to_a_session_open():
    rows, gaps = mock_history()
    rest = SeedREST(lambda: FIRST, rows, [])
    roll = MOCK_START + timedelta(hours=5)
    m = ConnectionManager(rest, hub_factory=lambda token: MockHub(token, type("S", (), {"now": FIRST, "interrupted": False})()),
                          clock=lambda: FIRST, monotonic=lambda: 0, minimum_bars=1, known_closed_gaps=gaps,
                          rollover_start=dict(contract_id=CID, history_start_utc=roll.isoformat()), snr_seed_days=3)
    m.step()
    assert rest.requests[0][1] == session_open_at_or_after(roll) > roll
    assert m.view()["completed"][0]["open_utc"] >= session_open_at_or_after(roll).isoformat()


def test_runtime_uses_seed_for_snr_only_and_publishes_post_observation_candles():
    src = SeededMock()
    runtime = Orchestrator("mock", approved_gaps=src.gaps)
    for _ in range(3):   # connect, then receive trades so the feed is fresh
        src.step()
    v = src.view()
    runtime.consume(v)
    pub = runtime.publication.get()
    assert pub.get("bundle"), (pub, runtime.last_error)
    b = pub["bundle"]
    assert pub["display"]["snr_seed_quality"]["status"] == "seeded"
    assert not pub["display"]["snr_seed_quality"]["historical_atr_exception_enabled"]
    assert "snr_seed_quality" not in b
    assert all(datetime.fromisoformat(c["open_utc"]) >= MOCK_START for bars in b["candles"].values() for c in bars)
    frames, previews, closures = aggregate(v["completed"], None, v["instrument"], b["snapshot"]["as_of_utc"], src.gaps)
    joined, gaps = seed_inputs(frames, closures, v["snr_seed"], v["instrument"], b["snapshot"]["as_of_utc"])
    ref = build_multitimeframe_signed_snr(joined, instrument=v["instrument"], as_of_utc=b["snapshot"]["as_of_utc"],
                                          known_closed_gaps_by_timeframe=gaps)["completed"]
    for tf in TIMEFRAMES:
        assert b["snapshot"]["timeframes"][tf]["snr"]["value"] == ref[tf]["value"], tf
        assert pub["display"]["warmup"][tf]["completed_bars"] == len(joined[tf])
    # The seed never reaches the published candle set; a synthetic view may not carry one.
    synthetic = Orchestrator("synthetic")
    from src.live_first_sources import Synthetic
    s = Synthetic(); s.step(); sv = dict(s.view(), snr_seed=v["snr_seed"])
    synthetic.consume(sv)
    assert synthetic.last_error == "seed_provider_only"


def test_contract_change_drops_the_seed_and_never_reuses_it():
    src = SeededMock()
    src.step()
    assert src.view()["snr_seed"] is not None
    old = src.manager.store
    other = dict(id="CON.F.US.MNQ.H27", name="MNQH27", symbolId="F.US.MNQ", activeContract=True,
                 tickSize=.25, tickValue=.5)
    src.rest.search_contracts = lambda **kw: [other]
    src.elapsed += 301          # next contract discovery
    src.manager.next_discover = 0
    src.manager.retry_at = 0
    src.manager._close_hub(); src.manager.connection = "disconnected"
    src.step()
    assert src.manager.store is not old and src.manager.store.snr_seed is None
    assert src.manager.reason == "rollover_start_contract_mismatch"   # the reviewed start is MNQZ26 only
    n = len(src.rest.requests)
    src.step()
    assert len(src.rest.requests) == n                                  # nothing fetched for the new contract


# ---- Backward compatibility with legacy UTC-aligned 4h records ------------------

def test_legacy_utc_4h_records_are_read_only_compatible(tmp_path):
    from src.live_contracts import legacy_utc_4h_records
    from src import session_storage
    from src.session_storage import SessionStorage
    from tests.fixtures.live_first.generate import instrument as synthetic_instrument
    # The recorder's fallback exists only for contracts that predate session
    # alignment; with the current contracts it must be the real scope.
    assert session_storage.legacy_utc_4h_records is legacy_utc_4h_records
    legacy = dict(candle4h(datetime(2026, 12, 10, 8, tzinfo=UTC), datetime(2026, 12, 10, 12, tzinfo=UTC)),
                  instrument=synthetic_instrument())
    old_reading = reading(datetime(2026, 12, 10, 8, tzinfo=UTC), datetime(2026, 12, 10, 12, tzinfo=UTC),
                          history=[dict(candle_utc="2026-12-10T04:00:00+00:00",
                                        available_at_utc="2026-12-10T08:00:00+00:00", value=-1.5)])
    at = "2026-12-10T12:00:00+00:00"
    for check in (lambda: validate_candle(legacy), lambda: validate_snr(old_reading, at)):
        with pytest.raises(ContractError):      # live/new data paths stay session aligned
            check()
        with legacy_utc_4h_records():
            check()
    with legacy_utc_4h_records():
        # Only the exact legacy shape: a UTC open with a nominal 4h close.
        with pytest.raises(ContractError):
            validate_candle(dict(legacy, close_utc="2026-12-10T11:00:00+00:00"))
        with pytest.raises(ContractError):
            validate_candle(dict(legacy, open_utc="2026-12-10T09:00:00+00:00", close_utc="2026-12-10T13:00:00+00:00"))
        # Session-aligned records remain valid in the same audit.
        validate_candle(dict(candle4h(et(2026, 12, 15, 14), et(2026, 12, 15, 17)), instrument=synthetic_instrument()))
    # A ledger recorded before the change (written under the legacy convention)
    # still audits and replays; new appends of the legacy shape are refused.
    with SessionStorage(tmp_path) as store:
        store.start_session("legacy", synthetic_instrument(), "2026-12-10", "2026-12-10T07:00:00+00:00")
        with legacy_utc_4h_records():
            store.append_candle("legacy", legacy, available_at_utc=at)
        assert store.verify("legacy")["events"] == 1
        assert store.candles_at("legacy", at, timeframe="4h") == [legacy]
        with pytest.raises(ContractError):
            store.append_candle("legacy", dict(legacy, open_utc="2026-12-10T04:00:00+00:00",
                                               close_utc="2026-12-10T08:00:00+00:00",
                                               available_at_utc="2026-12-10T08:00:00+00:00",
                                               received_at_utc="2026-12-10T08:00:00+00:00"),
                                available_at_utc=at)

# ---- Near-threshold classification ---------------------------------------------

def pine_direction(value):
    """Pine v6 comparison semantics: comparison operators round float operands to
    nine fractional digits (TradingView Pine docs, Type system > float)."""
    v = round(value, 9)
    return "bullish" if v > 1.25 else "bearish" if v < -1.25 else "neutral"


@pytest.mark.parametrize("value, python, pine", [
    (1.25, "neutral", "neutral"),                    # strict: exactly the threshold is neutral
    (-1.25, "neutral", "neutral"),
    (1.2500000006, "bullish", "bullish"),           # rounds to 1.250000001 > 1.25
    (-1.2500000006, "bearish", "bearish"),
    (1.2499999994, "neutral", "neutral"),
    (1.2500000004, "bullish", "neutral"),           # the only disagreement band:
    (-1.2500000004, "bearish", "neutral"),          # 0 < |v| - 1.25 < 5e-10
    (1.25 + 1e-15, "bullish", "neutral"),
    (1.2499999996, "neutral", "neutral"),           # rounds up to 1.25, still not > 1.25
])
def test_near_threshold_classification_strict_python_vs_pine_rounding(value, python, pine):
    from src.live_contracts import snr_direction
    assert snr_direction(value) == python
    assert pine_direction(value) == pine
    # Python and Pine can differ only when |v| exceeds 1.25 by less than 5e-10.
    differs = snr_direction(value) != pine_direction(value)
    assert differs == (0 < abs(value) - 1.25 < 5e-10)


def test_calculated_reading_on_the_threshold_is_neutral_and_consistent():
    """End to end: a reading exactly at +1.25 stays neutral (strict), and the
    published direction always equals the shared classifier of the value."""
    start = datetime(2026, 12, 14, 15, tzinfo=UTC)
    bars = []
    for i in range(15):          # close +1.25 per bar, constant true range 14:
        c = 100.0 + 1.25 * i     # SNR = (14 * 1.25) / 14 = 1.25 in exact arithmetic
        bars.append(dict(instrument=inst(), timeframe="1m", open_utc=(start + i * M).isoformat(),
                         close_utc=(start + (i + 1) * M).isoformat(),
                         available_at_utc=(start + (i + 1) * M).isoformat(),
                         received_at_utc=(start + (i + 1) * M).isoformat(), completed=True,
                         open=c, high=c + 7, low=c - 7, close=c, volume=1))
    r = calculate_signed_snr(bars, instrument=inst(), timeframe="1m",
                             as_of_utc=bars[-1]["received_at_utc"])["completed"]
    from src.live_contracts import snr_direction
    assert r["availability"] == "available" and abs(r["value"] - 1.25) < 1e-12
    assert r["direction"] == snr_direction(r["value"])
    # Whatever the last binary digit of the Wilder step, Python's strict rule and
    # Pine's nine-digit comparison agree unless the value is in (1.25, 1.25+5e-10).
    assert (r["direction"] == pine_direction(r["value"])) == (not 0 < r["value"] - 1.25 < 5e-10)
    assert r["value"] == 1.25 and r["direction"] == pine_direction(r["value"]) == "neutral"
# ---- Owner-approved A05 policy regressions -----------------------------------

def test_seed_only_and_missing_current_completed_bars_never_look_current():
    seed, frames, gaps, cutoff, obs = seeded_case()
    at = (obs + 30*M).isoformat()
    live, _ = session_minutes(obs)
    subset = live[:30]
    frames, previews, gaps = aggregate(subset, None, inst(), at, [])
    snr, _, quality = runtime_snr(frames, previews, gaps, seed, inst(), at)
    assert quality["status"] == "seeded"
    assert snr["completed"]["1m"]["availability"] == "available"
    for tf in ("1h", "4h"):
        assert snr["completed"][tf]["availability"] != "available"
        assert snr["completed"][tf]["candle_utc"] is None
        assert snr["provisional"][tf] is None
    # A missing trailing completed candle is not replaced by the last seed/live reading.
    stale = dict(frames, **{"1m": frames["1m"][:-1]})
    r, _, _ = runtime_snr(stale, previews, gaps, seed, inst(), at)
    assert r["completed"]["1m"]["availability"] == "missing"


def test_historical_exception_is_atr_only_and_never_approves_live_gap():
    start, end = et(2026, 12, 9, 18), et(2026, 12, 13, 18)
    historical, _ = session_minutes(start, 2)
    historical = historical[:60] + historical[119:]  # 59 missing minutes
    seed = build_snr_seed(inst(), provider_rows(historical),
        {tf: native(historical, tf) for tf in NATIVE_UNITS}, start, end, end, 500,
        allow_historical_atr_omissions=True)
    assert seed["diagnostics"]["historical_atr_only"]
    rows, _ = session_minutes(end)
    for count in (14, 15, 16, 18):
        cutoff = rows[count-1]["received_at_utc"]
        frames, previews, gaps = aggregate(rows[:count], None, inst(), cutoff, [])
        # Production/default runtime rejects even an internally consistent
        # opt-in seed until a separate explicit authorization is supplied.
        _, _, disabled = runtime_snr(frames, previews, gaps, seed, inst(), cutoff)
        assert disabled["status"] == "seed_rejected_observed_only"
        result, _, quality = runtime_snr(frames, previews, gaps, seed, inst(), cutoff,
                                        allow_historical_atr_omissions=True)
        assert quality["historical_atr_only"]
        r = result["completed"]["1m"]
        assert (r["availability"] == "available") == (count >= 15)
        if count >= 15:
            assert r["candle_utc"] == rows[count-1]["open_utc"]
            assert (r["change"] is not None) == (count >= 16)
            assert (r["slope"] is not None) == (count >= 18)
            assert all(datetime.fromisoformat(v["candle_utc"]) >= end for v in r["history"])
    with pytest.raises(ValueError, match="unclassified_base_gap"):
        aggregate(rows[:10] + rows[69:80], None, inst(), rows[79]["received_at_utc"], [])


def test_invalid_historical_seed_falls_back_to_observation_only():
    seed, frames, gaps, cutoff, _ = seeded_case()
    bad = deepcopy(seed)
    bad["diagnostics"]["calendar_policy"] = "unverified_holiday_approved"
    previews = {tf: None for tf in TIMEFRAMES}
    actual, inputs, quality = runtime_snr(frames, previews, gaps, bad, inst(), cutoff)
    plain = build_multitimeframe_signed_snr(frames, instrument=inst(), as_of_utc=cutoff,
                                          known_closed_gaps_by_timeframe=gaps)
    assert actual == plain and inputs == frames
    assert quality["status"] == "seed_rejected_observed_only"


def test_strict_runtime_rejects_even_listed_unexplained_historical_gap():
    seed, frames, gaps, cutoff, _ = seeded_case()
    bad = deepcopy(seed)
    del bad["candles"]["1h"][3]
    bars = bad["candles"]["1h"]
    actual = validate_candle_series(bars, inst(), "1h", cutoff)
    if bars[-1]["close_utc"] != bad["end_utc"]:
        actual.append((bars[-1]["close_utc"], bad["end_utc"]))
    bad["explained_gaps"]["1h"] = [list(pair) for pair in actual]
    with pytest.raises(ValueError, match="unexplained_seed_gap"):
        seed_inputs(frames, gaps, bad, inst(), cutoff)
