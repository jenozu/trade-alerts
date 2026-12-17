"""Live First v1.3: isolated, read-only orchestration over legacy calculations.

No signed SNR implementation, no execution, no historical pipeline changes.
The caller supplies a cumulative normalized 1m prefix and explicit clock.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
import json
import math
import os
import tempfile
from pathlib import Path
from threading import Lock
from zoneinfo import ZoneInfo

import pandas as pd

from src.live_contracts import (
    CONTRACT_TYPE, SCHEMA_VERSION, TIMEFRAMES, SNR_VERSION, ContractError,
    canonical_bytes, detached, digest, identity, require, utc, same_metadata, validate_candle,
    validate_candle_series, validate_instrument, validate_snapshot,
    validate_snapshot_sequence, validate_snr, stable_drawing_id,
)
from data_clock import filter_resampled_results_as_of
from resample import generate_standard_timeframes
from sessions import enrich_with_sessions, required_session_coverage
from bias import enrich_htf_bias, calculate_timeframe_bias, TIMEFRAME_DURATIONS, configured_timeframes
from vwap import enrich_vwap
from volume import enrich_volume_features
from snr import build_multitimeframe_snr  # legacy unsigned scoring input ONLY
from swings import enrich_swings
from liquidity import enrich_liquidity_features
from liquidity_registry import build_liquidity_registry
from fvg import enrich_fvg_features
from fvg_state import build_multitimeframe_fvg_objects, materialize_fvg_state_as_of
from pd_arrays import enrich_pd_array_features
from structure import enrich_structure_features
from dealing_range import enrich_dealing_ranges
from dol import enrich_draw_on_liquidity
from scorer import enrich_scores, add_score_change_events
from market_state import build_market_state
from validate_data import validate_market_data, classify_analysis_status, allowed_warnings_from_validation_config
from trade_planner import build_trade_plan
from live_setup_state import (
    arm_scenario, advance_scenario, scenario_id, _invalidated,
    REVERSAL_STATES, CONTINUATION_STATES, MONITOR_START, MONITOR_END,
)

ET = ZoneInfo("America/New_York")
# B02: a context-first snapshot is a fresh canonical NO ANALYSIS snapshot published
# before the full strategy finishes. It carries this explicit warning and is later
# superseded at the identical cutoff by the full-strategy revision.
CONTEXT_FIRST_WARNING = "Full strategy analysis pending: independent SNR/context only"

def is_context_first(snapshot):
    """True for a B02 context-first (partial, strategy-pending) snapshot."""
    return (snapshot.get("setup_state") == "NO ANALYSIS"
            and CONTEXT_FIRST_WARNING in (snapshot.get("warnings") or []))
STATE_MAP = {
    "ARMED": "WAIT", "LIQUIDITY_REACHED": "WATCH", "LEVEL_REACHED": "WATCH",
    "SWEEP_CONFIRMED": "WATCH", "DISPLACEMENT_CONFIRMED": "WATCH",
    "DISPLACEMENT_BREAK": "WATCH", "MSS_CONFIRMED": "READY", "ACCEPTANCE": "READY",
    "WAIT_RETEST": "READY", "RETEST_HOLDS": "READY", "MICRO_BOS": "READY",
    "ENTRY_VALID": "ENTRY VALID", "INVALIDATED": "INVALIDATED",
}

def iso(value):
    return pd.Timestamp(value).tz_convert("UTC").isoformat()

def unavailable_snr(tf):
    return dict(timeframe=tf, value=None, direction=None, slope=None, change=None,
                history=[], candle_utc=None, available_at_utc=None, completed=None,
                availability="unavailable", calculation_version=SNR_VERSION)

def _frame(bars):
    frame = pd.DataFrame([{
        "timestamp": c["open_utc"], "available_at": c["close_utc"],
        "open": c["open"], "high": c["high"], "low": c["low"], "close": c["close"],
        "volume": c["volume"], "source": c["instrument"]["data_source"],
        "symbol": "MNQ", "contract": c["instrument"]["contract_id"],
        "bar_complete": True,
    } for c in bars])
    for col in ("timestamp", "available_at"):
        frame[col] = pd.to_datetime(frame[col], utc=True)
    return frame

def legacy_features(frame, strategy, sessions, as_of, resampled=None):
    """Same in-memory stage order as run_pipeline; never call research stages or save files."""
    if resampled is None:
        resampled = filter_resampled_results_as_of(generate_standard_timeframes(frame), as_of=as_of)
    data = enrich_htf_bias(frame, resampled, strategy)
    data, _ = enrich_with_sessions(data, sessions, causal=True)
    data = enrich_vwap(data, strategy)
    data = enrich_volume_features(data, strategy)
    data = build_multitimeframe_snr(data, resampled["5m"].dataframe,
                                    resampled["15m"].dataframe, strategy)
    data = enrich_swings(data, strategy)
    data = enrich_liquidity_features(data, strategy)
    data, _ = enrich_fvg_features(data, strategy)
    data, _ = enrich_pd_array_features(data, strategy)
    data = enrich_structure_features(data, strategy)
    for scope in ("internal", "external"):
        for side in ("high", "low"):
            target = f"{scope}_structure_range_{side}"
            if target not in data:
                data[target] = data[f"active_{scope}_swing_{side}"]
    data = enrich_dealing_ranges(data, scopes=("internal", "external"))
    data = enrich_draw_on_liquidity(data, strategy)
    data = add_score_change_events(enrich_scores(data, strategy), strategy)
    return data, resampled

def _level(id_, kind, label, tf, lo, hi, source, status, available):
    # Contract requires exact quarter ticks even for reference zones. Never silently round.
    if lo is None or hi is None:
        return None
    if not all(math.isfinite(float(v)) and Decimal(str(v)) % Decimal("0.25") == 0
               for v in (lo, hi)) or lo > hi:
        return None
    return dict(id=id_, kind=kind, label=label, timeframe=tf,
                zone=dict(lower=float(lo), upper=float(hi)), source=source,
                status=status, available_at_utc=available)

def _evidence(kind, description, observed, known, key):
    return dict(id="e:" + digest([kind, key, observed])[:24], kind=kind,
                description=description, observed_at_utc=observed,
                available_at_utc=known, completed=True)

def _objective_timeframe(source):
    """Only map source timeframes supported by existing labels; unknown stays unavailable."""
    source = str(source)
    if source in ("pdh","pdl","previous_close","prior_day_half_back","pdc","half_back"):
        return "1d"
    if source in ("pmh","pml","asia_high","asia_low","london_high","london_low",
                  "overnight_high","overnight_low","week_high","week_low","ash","asl",
                  "loh","lol","onh","onl","cash_open","or5_high","or5_low","or15_high","or15_low","vwap"):
        return "session"
    if "5m" in source:
        return "5m"
    if "htf" in source:
        return None
    if "swing" in source or "equal" in source or "1m" in source:
        return "1m"
    return None

def _scenario_key(session, candidate, cutoff):
    # Legacy hash includes calendar day; shared stream uses the 18:00 trading day.
    # Use its thesis hash without the calendar-date prefix to avoid midnight churn.
    # Normalize to the session's trading date before computing the legacy hash.
    t = utc(cutoff, "scenario").astimezone(ET)
    trading = t.date() + timedelta(days=t.hour >= 18)
    canonical = pd.Timestamp(trading, tz=ET).isoformat()
    return "scenario:" + digest([session, scenario_id(candidate, canonical, "MNQ")])[:24]

def _phase(local, config):
    # Use the configured session boundaries rather than infer entry eligibility.
    t = local.strftime("%H:%M")
    for name in ("rth", "premarket", "overnight"):
        w = config["sessions"][name]
        a, b = w["start"], w["end"]
        if (a <= t < b if a < b else t >= a or t < b):
            return name
    return "other"

class ContinuousAnalysis:
    """One exact MNQ contract per instance. Immutable snapshots retained as JSON bytes.

    approved_gaps is a feed-owner assertion of exact closure intervals, not a
    holiday/calendar guess. A missing minute not explicitly classified blocks analysis.
    A cumulative prefix cannot be revised in-place; start a separate reconstruction.
    """
    def __init__(self, instrument, strategy, sessions, *, dataset_id,
                 max_completed_age_seconds, approved_gaps=(), analysis_origin="engine_recorded"):
        self.instrument = validate_instrument(instrument)
        self.strategy, self.sessions = deepcopy(strategy), deepcopy(sessions)
        require(isinstance(dataset_id, str) and bool(dataset_id.strip()), "engine", "dataset ID required")
        require(type(max_completed_age_seconds) in (float, int)
                and math.isfinite(max_completed_age_seconds) and max_completed_age_seconds > 0,
                "engine", "explicit positive freshness bound required")
        require(analysis_origin in ("engine_recorded", "engine_reconstructed"), "engine", "invalid engine origin")
        self.analysis_origin = analysis_origin
        self.dataset_id, self.bound = dataset_id, max_completed_age_seconds
        self.approved_gaps = {(utc(a,"gap"),utc(b,"gap")) for a,b in approved_gaps}
        self._history = []
        self._prefix = ()
        self._records = {}
        self._session = None
        self._last_cutoff = None
        self._sequence = 0
        self._last_processed = None
        self._config_version = digest([self.strategy, self.sessions])
        # B02: commits are token-guarded so a strategy result computed in the
        # background can never commit over a newer snapshot (no lost update).
        self._state_lock = Lock()
        self._token = 0

    @property
    def history(self):
        return tuple(json.loads(b) for b in self._history)

    def update(self, candles, **kwargs):
        """Reject malformed inputs transactionally; use replay() for future-containing histories.

        signed_snr is an optional mapping of the six shared readings for this exact
        stream, computed externally and already filtered for receipt-time visibility.
        It is display-only; legacy scoring continues using its own unsigned metric.
        strategy=False publishes a fresh context-first NO ANALYSIS snapshot without
        running the legacy strategy; revises=<snapshot id> supersedes that
        context-first snapshot at the identical cutoff with the full result.
        """
        validated, commit = self.prepare(candles, **kwargs)
        commit()
        return validated

    def last_snapshot(self):
        with self._state_lock:
            return json.loads(self._history[-1]) if self._history else None

    def prepare(self, candles, *, as_of_utc, connection="connected",
                provisional=None, signed_snr=None, snr_instrument=None, analysis_at_utc=None,
                publication_clock=None, strategy=True, revises=None):
        """Compute a validated snapshot against the current committed state without
        mutating it. Returns (snapshot, commit); commit() raises ContractError
        ("superseded") if any other snapshot was committed in between."""
        with self._state_lock:
            token, base_prefix, base_records = self._token, self._prefix, self._records
            base_session, base_sequence = self._session, self._sequence
            base_cutoff, base_processed = self._last_cutoff, self._last_processed
            prior = json.loads(self._history[-1]) if self._history else None
        cutoff = utc(as_of_utc, "engine.as_of")
        published = utc(analysis_at_utc or as_of_utc, "engine.analysis_at")
        require(published >= cutoff, "engine", "publication before cutoff")
        if revises is not None:
            # Only the immediately preceding context-first snapshot at the identical
            # cutoff may be superseded; never an older or a full snapshot.
            require(strategy and prior is not None and prior["snapshot_id"] == revises
                    and is_context_first(prior) and cutoff == base_cutoff,
                    "engine", "invalid context-first revision target")
        if base_cutoff is not None:
            if revises is None:
                require(cutoff > base_cutoff, "engine", "cutoffs must strictly increase")
            require(published >= utc(prior["analysis_at_utc"],"engine"),
                    "engine", "publication must not regress")
        # Series validation covers every per-candle check (B02: memoised by exact
        # input digest); one detached copy replaces per-candle detached copies.
        gaps = validate_candle_series(candles, self.instrument, "1m", as_of_utc)
        bars = detached(list(candles))
        prefix = tuple(canonical_bytes(c) for c in bars)
        require(prefix[:len(base_prefix)] == base_prefix, "engine", "completed history changed or truncated")
        if provisional is not None:
            provisional = validate_candle(provisional, self.instrument, as_of_utc)
            require(provisional["timeframe"] == "1m" and not provisional["completed"],
                    "engine", "provisional 1m required")
            require(utc(provisional["close_utc"],"engine") > cutoff, "engine", "expired provisional")
        last = bars[-1] if bars else None
        received = max((utc(c["received_at_utc"],"engine") for c in
                        bars + ([provisional] if provisional else [])), default=None)
        age = (cutoff - utc(last["close_utc"],"engine")).total_seconds() if last else None
        reasons = []
        freshness = "fresh"
        if last is None:
            freshness, reasons = "unknown", ["No completed candle"]
        elif connection != "connected" or age > self.bound:
            freshness, reasons = "stale", ["Disconnected or completed candle exceeds configured freshness bound"]
        elif any((utc(a,"gap"),utc(b,"gap")) not in self.approved_gaps for a,b in gaps):
            freshness, reasons = "degraded", ["Unclassified missing candle interval"]
        elif any(c["volume"] is None or min(c[k] for k in ("open","high","low","close")) <= 0
                 or utc(c["open_utc"],"engine").second != 0
                 or utc(c["open_utc"],"engine").microsecond != 0 for c in bars):
            freshness, reasons = "degraded", ["Missing volume, nonpositive price or misaligned minute"]
        local = cutoff.astimezone(ET)
        trading_day = (local.date() + timedelta(days=local.hour >= 18)).isoformat()
        session = "session:" + digest([identity(self.instrument), self.dataset_id, trading_day])[:24]
        records = deepcopy(base_records) if session == base_session else {}
        seq = base_sequence + 1 if session == base_session else 1
        if revises is not None:
            require(session == base_session, "engine", "revision must stay in its session")
        warnings = list(reasons)
        slots = {tf: {"structure": None, "snr": unavailable_snr(tf)} for tf in TIMEFRAMES}
        if signed_snr:
            require(snr_instrument is not None and same_metadata(validate_instrument(snr_instrument), self.instrument),
                    "engine", "signed SNR instrument mismatch")
        for tf, reading in (signed_snr or {}).items():
            require(tf in slots and reading.get("timeframe") == tf,"engine","SNR timeframe mismatch")
            slots[tf]["snr"] = validate_snr(reading, as_of_utc)
        feed = dict(connection=connection, freshness=freshness,
                    last_received_utc=received.isoformat() if received else None,
                    age_seconds=(cutoff-received).total_seconds() if received else None,
                    completed_age_seconds=age, max_completed_age_seconds=self.bound,
                    reason=reasons[0] if reasons else None, warnings=list(reasons))
        state = dict(contract_type=CONTRACT_TYPE, schema_version=SCHEMA_VERSION,
                     snapshot_id=f"{session}:{seq}", session_id=session, sequence=seq,
                     revision=prior["revision"]+1 if revises is not None else 0,
                     supersedes_id=revises, as_of_utc=cutoff.isoformat(),
                     analysis_at_utc=published.isoformat(), session_et=dict(
                        timezone="America/New_York", timestamp=local.isoformat(),
                        trading_date=trading_day, phase=_phase(local,self.sessions)),
                     instrument=self.instrument, feed=feed, last_completed_candle=last,
                     provisional_candle=provisional, timeframes=slots,
                     htf_context=None, ltf_momentum=None, alignment=None, levels=None,
                     liquidity=None, fair_value_gaps=None, support_resistance=None,
                     draw_on_liquidity=None, preferred_scenario=None, alternative_scenario=None,
                     setup_state="NO ANALYSIS", drawings=[], warnings=warnings, observations=[],
                     provenance=dict(analysis_origin=self.analysis_origin, strategy_version="legacy-adapter-v0.1",
                                     config_version=self._config_version, dataset_id=self.dataset_id))
        if freshness == "fresh" and not strategy:
            # Independent SNR/context publication: the legacy strategy has not run.
            # Strategy-only fields stay null and setup_state stays NO ANALYSIS.
            warnings.append(CONTEXT_FIRST_WARNING)
        if freshness == "fresh" and strategy:
            frame = _frame(bars)
            coverage = required_session_coverage(frame, self.sessions, as_of=cutoff)
            if coverage.missing_due:
                feed.update(freshness="degraded", reason="Required session coverage missing",
                            warnings=["Required session coverage missing"])
                warnings.append("Required session coverage missing: " + ", ".join(coverage.missing_due))
            else:
                resampled = filter_resampled_results_as_of(generate_standard_timeframes(frame), as_of=cutoff)
                needed = set(configured_timeframes(self.strategy)) | {"5m", "15m"}
                if any(resampled[tf].dataframe.empty for tf in needed):
                    feed.update(freshness="degraded", reason="Completed timeframe warmup missing",
                                warnings=["Completed timeframe warmup missing"])
                    warnings.append("Completed timeframe warmup missing")
            if feed["freshness"] == "fresh":
                report = validate_market_data(frame)
                allowed = set(allowed_warnings_from_validation_config(self.sessions))
                # Contract gap check above already classified every exact gap.
                allowed.add("timestamp_gaps")
                quality = classify_analysis_status(report, allowed_warning_categories=allowed)
                if quality.status != "pass":
                    feed.update(freshness="degraded", reason="Legacy data quality check failed",
                                warnings=list(quality.reasons))
                    warnings.extend(quality.reasons)
            if feed["freshness"] == "fresh":
                data, resampled = legacy_features(frame, self.strategy, self.sessions, cutoff, resampled)
                # A legacy event is labelled at its nominal close; receipt-aware
                # knowledge is the latest receipt in the causal prefix through that close.
                closes = [utc(c["close_utc"],"engine") for c in bars]
                receipts = []
                for c in bars:
                    t = utc(c["received_at_utc"],"engine")
                    receipts.append(max(t, receipts[-1]) if receipts else t)
                from bisect import bisect_right
                def known(t):
                    instant = utc(iso(t),"engine")
                    i = bisect_right(closes, instant)-1
                    return max(instant, receipts[i] if i >= 0 else instant).isoformat()
                legacy = build_market_state(data, as_of=cutoff, symbol="MNQ",
                    contract=self.instrument["contract_id"], strategy_config=self.strategy,
                    data_quality={"analysis_status":"pass"}, freshness={"status":"fresh"})
                self._adapt(state, legacy, data, resampled, known, records,
                            new_bar=(bars[-1]["open_utc"] != base_processed))
        # A stale/failed snapshot must not expose signed readings as current signals.
        if feed["freshness"] != "fresh":
            for tf in TIMEFRAMES:
                slots[tf]["snr"] = unavailable_snr(tf)
        state["warnings"] = list(dict.fromkeys(state["warnings"]))
        if publication_clock is not None:
            actual = utc(publication_clock(), 'engine.publication')
            require(actual >= published, 'engine', 'publication clock regressed')
            state['analysis_at_utc'] = actual.isoformat()
        validated = validate_snapshot(state)
        ran_strategy = strategy and bars and feed["freshness"] == "fresh"
        def commit():
            # Commit all mutable state only after contract validation, and only if
            # nothing else committed since this computation captured its base.
            with self._state_lock:
                require(self._token == token, "engine", "superseded")
                self._history.append(canonical_bytes(validated))
                self._prefix, self._records, self._session = prefix, records, session
                self._sequence, self._last_cutoff = seq, cutoff
                if ran_strategy:
                    self._last_processed = bars[-1]["open_utc"]
                self._token += 1
        return validated, commit

    def _adapt(self, wire, legacy, data, resampled, known, records, *, new_bar):
        warnings, observations = wire["warnings"], wire["observations"]
        last = wire["last_completed_candle"]
        stamp, event_at = last["open_utc"], known(last["close_utc"])
        cutoff = wire["as_of_utc"]
        local = utc(cutoff,"engine").astimezone(ET)
        row = data.iloc[-1]
        wire["setup_state"] = "WAIT"
        wire["htf_context"] = legacy["bias"].get("htf_bias") if legacy["bias"].get("htf_bias_known_count",1) else None
        # Signed SNR is descriptive; no signed calculation or CHoCH bias flip here.
        reading = wire["timeframes"]["1m"]["snr"]
        if (reading["availability"] == "available" and reading["completed"] and
                utc(reading["candle_utc"],"SNR")==utc(stamp,"engine")):
            wire["ltf_momentum"] = reading["direction"]
        if wire["htf_context"] in ("bullish", "bearish") and wire["ltf_momentum"] in ("bullish", "bearish"):
            wire["alignment"] = "aligned" if wire["htf_context"] == wire["ltf_momentum"] else "disagreement"
        def add_obs(kind, desc, observed, available, key):
            item = _evidence(kind, desc, observed, available, key)
            if not any(o["id"] == item["id"] for o in observations):
                observations.append(item)
            return item
        for section in ("structure", "displacement", "liquidity", "fvgs"):
            # Exact last-row event flags, not rolling "recent" assertions relabelled as events.
            for key, val in sorted(legacy[section].items()):
                if val is True and not key.startswith("recent_") and (
                    key.endswith(("_bos","_mss","_choch","_event","_sweep","_displacement",
                                  "_retest_hold","_created","_invalidated"))):
                    add_obs(section, key, stamp, event_at, key)
        structure = legacy["structure"].get("internal_structure_trend")
        if structure is not None:
            wire["timeframes"]["1m"]["structure"] = add_obs("structure", str(structure),stamp,event_at,"1m")
        for tf in TIMEFRAME_DURATIONS:
            if tf not in TIMEFRAMES:
                continue
            frame = resampled[tf].dataframe
            if frame.empty:
                continue
            bias = calculate_timeframe_bias(frame, timeframe=tf, config=self.strategy)
            if not bias.empty:
                b = bias.iloc[-1]
                wire["timeframes"][tf]["structure"] = add_obs(
                    "structure", f"{tf} legacy structural bias: {b[f'bias_{tf}']}",
                    iso(b["timestamp"]), known(b["available_at"]),tf)
        levels = []
        names = {"pdh":"pdh","pdl":"pdl","pmh":"pmh","pml":"pml","asia_high":"ash",
                 "asia_low":"asl","london_high":"loh","london_low":"lol",
                 "overnight_high":"onh","overnight_low":"onl","week_high":"week_high",
                 "week_low":"week_low","cash_open":"rth_open","or5_high":"or5_high",
                 "or5_low":"or5_low","or15_high":"or15_high","or15_low":"or15_low"}
        for label,col in names.items():
            source = col
            status = "developing" if col.startswith("week_") else "final"
            value = row.get(col)
            if pd.isna(value):
                source, status = "developing_"+col, "developing"
                value = row.get(source)
            if value is None or pd.isna(value):
                continue
            # Find start of the current contiguous value/status run in this session.
            series = data[source]
            same = series.eq(value) & data["session_date"].eq(row["session_date"])
            start = len(data)-1
            while start > 0 and bool(same.iloc[start-1]):
                start -= 1
            level = _level("session:"+label,"session_level",label,"session",value,value,
                           "legacy.sessions."+source,status,known(data.iloc[start]["available_at"]))
            if level:
                levels.append(level)
        wire["levels"] = levels
        pools = []
        for p in build_liquidity_registry(data,self.strategy).to_dict("records"):
            tf = p["timeframe"]
            if tf not in (*TIMEFRAMES,"1d","session"):
                continue
            level = _level("pool:"+p["pool_id"],"liquidity",p["source"],tf,p["level"],p["level"],
                           "legacy.liquidity_registry",p["state"],known(p["created_at"]))
            if level:
                pools.append(level)
            for field in ("swept_at","broken_at","reclaimed_at","invalidated_at"):
                if pd.notna(p[field]):
                    add_obs("liquidity_"+field.removesuffix("_at"),p["source"]+" "+field.removesuffix("_at"),
                            iso(p[field]),known(p[field]),p["pool_id"])
        wire["liquidity"] = pools
        frames = {tf: resampled[tf].dataframe for tf in TIMEFRAMES
                  if tf!="1m" and not resampled[tf].dataframe.empty}
        frames["1m"] = data
        fvgs = materialize_fvg_state_as_of(build_multitimeframe_fvg_objects(frames,self.strategy),
                                           as_of=pd.Timestamp(cutoff))
        wire["fair_value_gaps"] = []
        for f in fvgs.to_dict("records"):
            level = _level("fvg:"+digest([f["timeframe"],f["direction"],iso(f["creation_time"])])[:24],
                "fvg",f["direction"]+" FVG",f["timeframe"],f["lower_bound"],f["upper_bound"],
                "legacy.fvg_state",f["state_as_of"],known(f["available_at"]))
            if level:
                wire["fair_value_gaps"].append(level)
                for field in ("first_touch_time","retest_hold_time","full_fill_time","invalidation_time","inverse_fvg_time"):
                    if pd.notna(f[field]):
                        add_obs("fvg_"+field.removesuffix("_time"),level["label"]+" "+field.removesuffix("_time"),
                                iso(f[field]),known(f[field]),level["id"])
        wire["support_resistance"] = []
        for z in legacy["support_resistance"]["zones"]:
            # Only serialize explicitly timestamped exact bounds; no midpoint rounding.
            if all(z.get(k) is not None for k in ("zone_lower","zone_upper","available_at")):
                level = _level("sr:"+digest([z.get("sources"),z["zone_lower"],z["zone_upper"]])[:24],
                    "support_resistance",str(z.get("zone_side","zone")),"1m",z["zone_lower"],z["zone_upper"],
                    "legacy.confluence_zones","active",known(z["available_at"]))
                if level:
                    wire["support_resistance"].append(level)
        primary = legacy["draw_on_liquidity"]["primary"]
        if primary is not None:
            price = primary.get("price")
            tf = _objective_timeframe(primary["target_type"])
            if tf:
                wire["draw_on_liquidity"] = _level("dol:"+str(primary["target_type"]),
                    "liquidity_objective",str(primary["target_type"]),tf,price,price,
                    "legacy.dol","active",event_at)
            else:
                warnings.append("Legacy DOL source timeframe unavailable")
        self._adapt_scenarios(wire, legacy, records, stamp=stamp, event_at=event_at, new_bar=new_bar)

    def _adapt_scenarios(self, wire, legacy, records, *, stamp, event_at, new_bar):
        """Serialize existing planner hypotheses and advance legacy confirmation state."""
        warnings, observations = wire["warnings"], wire["observations"]
        cutoff = wire["as_of_utc"]
        local = utc(cutoff,"engine").astimezone(ET)
        plan = build_trade_plan(legacy,self.strategy)
        in_window = MONITOR_START <= (local.hour,local.minute) < MONITOR_END
        current = {}
        for role, key in (("preferred","preferred"),("alternative","alternate")):
            candidate = plan[key]
            if candidate is None:
                continue
            sid = _scenario_key(wire["session_id"],candidate,cutoff)
            current[role] = sid
            if sid not in records:
                record,_ = arm_scenario(candidate,legacy)
                records[sid] = {"record":record,"candidate":deepcopy(candidate),"evidence":{},
                                "known":event_at,"role":role}
            item = records[sid]
            item["role"] = role
            if new_bar:
                before = item["record"]["current_state"]
                if in_window:
                    item["record"],_ = advance_scenario(item["record"],item["candidate"],legacy)
                elif _invalidated(item["record"],item["candidate"],legacy):
                    item["record"]["current_state"] = "INVALIDATED"
                after = item["record"]["current_state"]
                if after != before:
                    item["evidence"][after] = _evidence("legacy_transition",after,stamp,event_at,[sid,after])
        # Retain an absent thesis only in its previous unoccupied slot; never re-rank it.
        for sid,item in sorted(records.items()):
            if sid not in current.values() and item["role"] is not None:
                if new_bar and _invalidated(item["record"],item["candidate"],legacy):
                    before = item["record"]["current_state"]
                    item["record"]["current_state"] = "INVALIDATED"
                    if before != "INVALIDATED":
                        item["evidence"]["INVALIDATED"] = _evidence("legacy_transition","INVALIDATED",stamp,event_at,[sid,"INVALIDATED"])
                if item["role"] not in current:
                    current[item["role"]] = sid
                else:
                    item["role"] = None
        for role,sid in current.items():
            item = records[sid]
            candidate = item["candidate"]
            raw = item["record"]["current_state"]
            state = STATE_MAP[raw]
            present = plan["preferred" if role=="preferred" else "alternate"]
            qualified = present is not None and sid == _scenario_key(wire["session_id"],present,cutoff)
            if not qualified and state != "INVALIDATED":
                state = "WAIT"
            family = candidate["setup"]["family"]
            stages = REVERSAL_STATES if family=="reversal" else CONTINUATION_STATES
            evidence = item["evidence"]
            for e in evidence.values():
                if not any(o["id"] == e["id"] for o in observations):
                    observations.append(e)
            checklist = []
            for stage in stages:
                if stage in ("ARMED","WAIT_RETEST","INVALIDATED"):
                    continue
                e = evidence.get(stage)
                if e and not any(o["id"] == e["id"] for o in observations):
                    observations.append(e)
                checklist.append(dict(id=stage,description=stage.replace("_"," ").lower(),
                                      status="completed" if e else "outstanding",
                                      evidence_id=e["id"] if e else None))
            zone = candidate["entry_zone"]
            lo,hi = zone["lower"],zone["upper"]
            stop = candidate["stop_loss"]["price"]
            entry = _level(sid,"entry","entry","1m",lo,hi,"legacy.planner","active",item["known"])
            stop_level = _level(sid,"stop","stop","1m",stop,stop,"legacy.planner","active",item["known"])
            long = candidate["direction"] == "long"
            valid_risk = entry and stop_level and (stop < lo if long else stop > hi)
            targets = []
            for name,t in candidate["targets"].items():
                if t and (t["price"] > hi if long else t["price"] < lo):
                    tf = _objective_timeframe(t["source"])
                    if tf:
                        level = _level(sid+":"+name,"structural_objective",name.upper()+": "+str(t["source"]),
                            tf,t["price"],t["price"],"legacy.planner."+str(t["source"]),"active",item["known"])
                        if level:
                            targets.append(level)
            if state=="ENTRY VALID" and not (new_bar and in_window and qualified and valid_risk and
                    present["scenario_status"]=="ENTRY VALID" and
                    present["stop_loss"]["price"] == stop and
                    present["entry_zone"] == candidate["entry_zone"] and
                    present["targets"] == candidate["targets"] and
                    all(c["status"]=="completed" for c in checklist) and
                    (self.instrument["metadata_verified"] or self.instrument["data_source"]=="synthetic")):
                state = "READY"
            scenario = dict(id=sid,direction=candidate["direction"],family=family,preference=role,state=state,
                evidence_ids=sorted(e["id"] for e in evidence.values()),
                htf_context=wire["htf_context"] or "unavailable",ltf_momentum=wire["ltf_momentum"] or "unavailable",
                confirmations=checklist,entry_zone=entry["zone"] if valid_risk else None,
                stop_loss=stop if valid_risk else None,targets=targets if valid_risk else [],
                invalidation_conditions=[x["reason"] for x in candidate["invalidation_criteria"]],
                risk_distance_points=float(hi-stop if long else stop-lo) if valid_risk else None,
                risk_warnings=list(candidate["quality"]["downgrade_reasons"])+
                    (["Legacy planner qualifications; Live First target/risk policy pending"] if valid_risk else
                     ["Exact tick-aligned entry/stop unavailable"]))
            wire["preferred_scenario" if role=="preferred" else "alternative_scenario"] = scenario
        states = [wire[k]["state"] for k in ("preferred_scenario","alternative_scenario") if wire[k]]
        wire["setup_state"] = next((s for s in ("ENTRY VALID","READY","WATCH","WAIT","INVALIDATED") if s in states),"WAIT")
        if not in_window:
            warnings.append("Analysis available; legacy new-entry window is closed")
        if wire["ltf_momentum"] is None:
            warnings.append("Signed SNR momentum unavailable")
        warnings.append("Legacy planner point objectives; Live First structural target-zone ranking pending")
        # Retain exact planner entry/stop references only when representable.
        for role in ("preferred_scenario","alternative_scenario"):
            scenario = wire[role]
            if not scenario or scenario["entry_zone"] is None or scenario["state"] == "INVALIDATED":
                continue
            sid = scenario["id"]
            known_at = records[sid]["known"]
            parts = [("entry",scenario["entry_zone"]),
                     ("stop",{"lower":scenario["stop_loss"],"upper":scenario["stop_loss"]})]
            parts += [(t["id"],t["zone"]) for t in scenario["targets"]]
            for name,bounds in parts:
                dtype = "horizontal_line" if bounds["lower"] == bounds["upper"] else "zone"
                target = next((t for t in scenario["targets"] if t["id"] == name),None)
                wire["drawings"].append(dict(id=stable_drawing_id(self.instrument,wire["session_id"],sid+":"+name,dtype),
                    type=dtype,label=target["label"] if target else name,zone=bounds,
                    timeframe=target["timeframe"] if target else "1m",scenario_id=sid,
                    source="legacy.planner",status="stale" if scenario["state"]=="WAIT" else "active",
                    available_at_utc=known_at))
        for level in wire["levels"] + wire["liquidity"] + wire["fair_value_gaps"] + wire["support_resistance"]:
            if level["status"] not in ("active","final","developing","untouched","approached","mitigated"):
                continue
            dtype = "horizontal_line" if level["zone"]["lower"] == level["zone"]["upper"] else "zone"
            wire["drawings"].append(dict(id=stable_drawing_id(self.instrument,wire["session_id"],level["id"],dtype),
                type=dtype,label=level["label"],zone=level["zone"],timeframe=level["timeframe"],
                scenario_id=None,source=level["source"],status="active",available_at_utc=level["available_at_utc"]))

    def replay(self, candles, cutoffs):
        """Publish only receipt-visible completed prefixes, chronological explicit cutoffs."""
        require(self.analysis_origin == "engine_reconstructed", "engine", "replay needs reconstruction origin")
        bars = list(candles)
        for cutoff in cutoffs:
            t = utc(cutoff,"replay")
            yield self.update([c for c in bars if utc(c["received_at_utc"],"replay")<=t],
                              as_of_utc=cutoff)

def write_snapshot(snapshot, directory):
    """Single-writer local publisher: immutable history then atomic latest projection."""
    state = validate_snapshot(snapshot)
    directory = Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    payload = canonical_bytes(state)
    target = directory / (digest(state["snapshot_id"])+".json")
    # Publish complete bytes atomically with no overwrite of an existing history ID.
    # A filesystem without hard-link support is intentionally rejected.
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.link(temp, target)
    finally:
        temp.unlink()
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        temp.replace(directory / "latest.json")
    finally:
        temp.unlink(missing_ok=True)
    return target
