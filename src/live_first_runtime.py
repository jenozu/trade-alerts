"""Single-owner read-only Live First runtime. No provider persistence or orders."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from threading import Lock
from time import monotonic
from uuid import uuid4
from typing import Protocol

from src.live_contracts import (TIMEFRAMES, utc, validate_candle_series,
    validate_candle, validate_instrument, validate_snapshot, same_metadata,
    source_namespace, canonical_bytes, digest, candle_close, session_bucket,
    session_buckets_between, is_session_open, is_scheduled_trading_minute,
    session_open_at_or_after)
from src.live_first_analysis import ContinuousAnalysis
from src.contextual_runtime import contextual_display, diagnostic_only_feed, observation_feed
from src.signed_snr import build_multitimeframe_signed_snr, PERIOD as SNR_PERIOD
from structure import load_strategy_config
from sessions import load_sessions_config

UTC = timezone.utc
MINUTE = timedelta(minutes=1)

class Recorder(Protocol):
    """Optional synthetic-only integration seam; no storage implementation."""
    def publish(self, bundle: dict) -> None: ...
    def close(self) -> None: ...

def stamp(value):
    return utc(value, "runtime")

def bucket(start, minutes):
    return datetime.fromtimestamp(int(start.timestamp()) // (minutes*60) * minutes*60, UTC)

# Completed bars a timeframe needs before its first signed SNR value: Wilder ATR
# seeds on PERIOD true ranges and the momentum compares close[0] with close[PERIOD].
SNR_REQUIRED_BARS = SNR_PERIOD + 1

def readiness(completed_snr, frames, feed, ready):
    """Per-timeframe warmup status for display. Readings are the validated
    completed signed SNR values; they are context only. Actionable analysis
    stays suppressed (engine sees not-connected) until every timeframe is ready."""
    frames_ready = {tf: dict(availability=r["availability"], completed_bars=len(frames.get(tf, ())),
                             required_bars=SNR_REQUIRED_BARS) for tf, r in completed_snr.items()}
    not_ready = [tf for tf, r in completed_snr.items() if r["availability"] != "available"]
    if feed.get("freshness") != "fresh" or feed.get("connection") != "connected":
        state = "feed_unhealthy"
    elif not ready:
        state = "warming_up"
    else:
        state = "ready"
    return dict(warmup=frames_ready, warmup_snr=deepcopy(completed_snr),
                analysis_gate=dict(state=state, not_ready=not_ready),
                provider_feed=deepcopy(feed))

def aggregate(rows, preview, instrument, cutoff, approved):
    """Full-bucket aggregation of live 1m rows. 1m..1h buckets are UTC buckets,
    identical to CME session buckets; 4h buckets are CME session aligned
    (18:00 ET open, shortened 14:00-17:00 ET final bucket, DST aware). Partial
    buckets are excluded; missing higher buckets are classified only if each
    omitted bucket intersects an explicitly classified base closure.
    """
    gaps = validate_candle_series(rows, instrument, "1m", cutoff)
    allowed = {(stamp(a), stamp(b)) for a,b in approved}
    if any((stamp(a), stamp(b)) not in allowed for a,b in gaps):
        raise ValueError("unclassified_base_gap")
    if preview is not None:
        validate_candle(preview, instrument, cutoff)
        if preview["completed"] or preview["timeframe"] != "1m" or stamp(preview["close_utc"]) <= stamp(cutoff):
            raise ValueError("invalid_preview")
        if rows and stamp(preview["open_utc"]) < stamp(rows[-1]["close_utc"]):
            raise ValueError("overlapping_preview")
    completed, provisional, closures = {}, {}, {}
    def combine(group, tf, start, done):
        end = candle_close(tf, start)
        received = max(stamp(c["received_at_utc"]) for c in group)
        return validate_candle(dict(group[0], timeframe=tf, open_utc=start.isoformat(),
            close_utc=end.isoformat(), available_at_utc=received.isoformat(),
            received_at_utc=received.isoformat(), completed=done,
            high=max(c["high"] for c in group), low=min(c["low"] for c in group),
            close=group[-1]["close"], volume=(sum(c["volume"] for c in group)
            if all(c["volume"] is not None for c in group) else None)), instrument, cutoff)
    for tf,n in TIMEFRAMES.items():
        if n == 1:
            completed[tf], provisional[tf], closures[tf] = rows, preview, gaps
            continue
        groups = {}
        for c in rows:
            bounds = session_bucket(tf, stamp(c["open_utc"]))
            if bounds is not None:  # None: a minute in the 17:00-18:00 ET halt (4h only)
                groups.setdefault(bounds, []).append(c)
        full = []
        for (start,end),group in groups.items():
            size = int((end-start)/MINUTE)
            if len(group)==size and all(stamp(c["open_utc"])==start+i*MINUTE for i,c in enumerate(group)):
                full.append(combine(group, tf, start, True))
        completed[tf] = full
        classified = []
        for a,b in validate_candle_series(full,instrument,tf,cutoff):
            # Each omitted bucket must intersect an explicitly approved base closure.
            # The 17:00-18:00 ET halt holds no 4h bucket; its 1m closure is still
            # required to be approved above.
            if all(any(lo<hi_b and hi>lo_b for lo,hi in allowed)
                   for lo_b,hi_b in session_buckets_between(tf, stamp(a), stamp(b))):
                classified.append((a,b))
        closures[tf] = classified
        provisional[tf] = None
        current = session_bucket(tf, stamp(cutoff))
        if current is not None:
            start = current[0]
            group = list(groups.get(current,[]))
            if preview and session_bucket(tf, stamp(preview["open_utc"]))==current: group.append(preview)
            if group and all(stamp(c["open_utc"])==start+i*MINUTE for i,c in enumerate(group)):
                provisional[tf] = combine(group,tf,start,False)
    return completed, provisional, closures

def seed_inputs(frames, closures, seed, instrument, cutoff, *,
                allow_historical_atr_omissions=False):
    """Signed SNR inputs: same-contract pre-observation seed bars + live frames.

    The seed (built and cross-checked by the feed adapter) only initializes SNR.
    Strict history may also initialize the close lookback; exception-bearing
    history is ATR-only. It is never published as chart candles or given to
    the structure engine. It must end at a CME session open S, every seed bar
    must close by S, and live bars must open at or after S (no overlap, no
    duplicate). The adapter lists every gap it explained (regular schedule or
    explicitly authorized historical ATR uncertainty); the list must equal the seed's
    actual gaps (plus the trailing interval to S), so an unlisted gap is refused
    rather than approved. The seed-to-live junction is classified only when the
    live frame starts exactly at S. Any other gap stays unknown and blocks SNR.
    Returns (candles_by_tf, gaps_by_tf); without a seed, inputs are unchanged.
    """
    if seed is None:
        return frames, closures
    if (set(seed) != {"start_utc", "end_utc", "candles", "explained_gaps", "diagnostics"}
            or set(seed["candles"]) != set(TIMEFRAMES) or set(seed["explained_gaps"]) != set(TIMEFRAMES)):
        raise ValueError("invalid_seed")
    begin, end = stamp(seed["start_utc"]), stamp(seed["end_utc"])
    if not is_session_open(end):
        raise ValueError("seed_end_not_session_open")
    if not is_session_open(begin) or begin >= end or any(
            bars and stamp(bars[0]["open_utc"]) < begin for bars in seed["candles"].values()):
        raise ValueError("invalid_seed")
    d = seed["diagnostics"]
    if (not isinstance(d, dict) or type(allow_historical_atr_omissions) is not bool
            or d.get("policy_version") != "a05-owner-policy-v1"
            or d.get("calendar_policy") != "regular_schedule_only"
            or d.get("reviewed_closures") != 0
            or type(d.get("historical_atr_exception_enabled")) is not bool
            or (d["historical_atr_exception_enabled"] and not allow_historical_atr_omissions)
            or type(d.get("historical_atr_only")) is not bool
            or type(d.get("unverified_omission_minutes")) is not int
            or d["unverified_omission_minutes"] < 0
            or d["historical_atr_only"] != bool(d["unverified_omission_minutes"])
            or (d["historical_atr_only"] and not d["historical_atr_exception_enabled"])
            or type(d.get("longest_unverified_omission_minutes")) is not int
            or not 0 <= d["longest_unverified_omission_minutes"] <= min(59, d["unverified_omission_minutes"])):
        raise ValueError("invalid_seed_policy")
    out, gaps = {}, {}
    for tf in TIMEFRAMES:
        bars = seed["candles"][tf]
        inner = validate_candle_series(bars, instrument, tf, cutoff)
        if bars and stamp(bars[-1]["close_utc"]) > end:
            raise ValueError("seed_overlaps_observation")
        live = frames[tf]
        if live and stamp(live[0]["open_utc"]) < end:
            raise ValueError("seed_overlaps_observation")
        trailing = [(bars[-1]["close_utc"], seed["end_utc"])] if bars and stamp(bars[-1]["close_utc"]) < end else []
        listed = {(stamp(a), stamp(b)) for a, b in seed["explained_gaps"][tf]}
        if listed != {(stamp(a), stamp(b)) for a, b in list(inner) + trailing}:
            raise ValueError("unexplained_seed_gap")
        # In strict mode a self-consistent list is not enough: every omitted
        # interval must be entirely outside the regular trading schedule.
        if not d["historical_atr_only"] and any(
                is_scheduled_trading_minute(a) or session_open_at_or_after(a) < b
                for a, b in listed):
            raise ValueError("unexplained_seed_gap")
        junction = []
        if trailing and live and stamp(live[0]["open_utc"]) == end:
            junction = [(bars[-1]["close_utc"], live[0]["open_utc"])]
        out[tf] = list(bars) + list(live)
        gaps[tf] = list(inner) + junction + list(closures[tf])
    return out, gaps


def expected_observed_opens(seed, cutoff):
    """Latest regularly scheduled complete bucket, never earlier than observation.
    A seed-only completed value is not current, even with fresh 1m data."""
    end = stamp(seed["end_utc"])
    cutoff = stamp(cutoff)
    expected = {}
    for tf in TIMEFRAMES:
        t = cutoff.replace(second=0, microsecond=0) - MINUTE
        while t >= end:
            if is_scheduled_trading_minute(t):
                bounds = session_bucket(tf, t)
                if bounds is not None:
                    if bounds[1] <= cutoff:
                        break
                    t = bounds[0] - MINUTE
                    continue
            t -= MINUTE
        expected[tf] = max(end, bounds[0]).isoformat() if t >= end else end.isoformat()
    return expected


def runtime_snr(frames, previews, gaps, seed, instrument, cutoff, *,
                allow_historical_atr_omissions=False):
    """Fall back on observed candles if only the historical seed is invalid.
    Live aggregation is already validated independently and is never retried
    with any historical gap permission."""
    quality = {"status": "observed_only"}
    try:
        inputs, allowed = seed_inputs(frames, gaps, seed, instrument, cutoff,
            allow_historical_atr_omissions=allow_historical_atr_omissions)
    except (ValueError, KeyError, TypeError):
        seed = None
        inputs, allowed = frames, gaps
        quality = {"status": "seed_rejected_observed_only"}
    expected, momentum_start = {}, {}
    eligible_previews = {k:v for k,v in previews.items() if v is not None}
    if seed is not None:
        quality = {"status": "seeded", **seed["diagnostics"]}
        expected = expected_observed_opens(seed, cutoff)
        if seed["diagnostics"]["historical_atr_only"]:
            momentum_start = {tf: seed["end_utc"] for tf in TIMEFRAMES}
        # No historical-only or stale completed value/preview is current.
        eligible_previews = {tf: v for tf, v in eligible_previews.items()
                             if frames[tf] and stamp(frames[tf][-1]["open_utc"]) >= stamp(expected[tf])}
    snr = build_multitimeframe_signed_snr(inputs, instrument=instrument, as_of_utc=cutoff,
        provisional_by_timeframe=eligible_previews, known_closed_gaps_by_timeframe=allowed,
        expected_completed_open_by_timeframe=expected,
        momentum_start_by_timeframe=momentum_start)
    return snr, inputs, quality


class Publication:
    """Atomic in-memory latest envelope; expiry is independent of producer thread."""
    def __init__(self, lease_seconds=20):
        self.lock=Lock(); self.lease=lease_seconds; self.value=None; self.at=0
    def set(self, value):
        with self.lock: self.value=deepcopy(value); self.at=monotonic()
    def updating(self, mode):
        """Mark a recalculation in progress.

        The last validated bundle stays visible, explicitly labelled "updating",
        but its original lease is NOT extended: if recalculation outlasts the
        lease the envelope still expires to an unavailable state. Without a
        current bundle an explicit unavailable "calculating" envelope is set.
        """
        with self.lock:
            if (self.value is not None and self.value.get("bundle") is not None
                    and monotonic()-self.at < self.lease):
                self.value=dict(self.value,status="updating"); return
            self.value={"mode":mode,"status":"calculating","bundle":None}; self.at=monotonic()
    def get(self):
        with self.lock:
            if self.value is None: return {"status":"starting","bundle":None}
            # >= : a zero lease is expired even within one coarse clock tick
            # (Windows monotonic resolution is ~15.6 ms).
            if monotonic()-self.at >= self.lease:
                return {"mode":self.value["mode"],"status":"publication_expired","bundle":None}
            return deepcopy(self.value)

class Orchestrator:
    def __init__(self, mode="synthetic", *, approved_gaps=(), recorder=None, publication=None):
        if mode not in ("synthetic","mock","live"): raise ValueError("unknown runtime mode")
        if recorder is not None and mode!="synthetic": raise ValueError("provider recording disabled")
        self.mode=mode; self.approved=tuple(approved_gaps); self.recorder=recorder
        self.publication=publication or Publication()
        self.strategy=load_strategy_config(); self.sessions=load_sessions_config()
        self.engine=None; self.key=None; self.prefix=[]; self.last_cutoff=None
        self.run=uuid4().hex; self.epoch=0; self.failed=False; self.was_blocked=False
        self.last_preview=None; self.last_feed=None; self.last_error=None
        self.processed=0
    def block(self, reason):
        self.was_blocked=True
        self.publication.set(dict(mode=self.mode,status=reason,bundle=None))
    def _new_engine(self, instrument, key, bound):
        self.epoch+=1
        self.engine=ContinuousAnalysis(instrument,self.strategy,self.sessions,
            dataset_id=f"{self.mode}:{self.run}:{self.epoch}",max_completed_age_seconds=bound,
            approved_gaps=self.approved,analysis_origin="engine_reconstructed" if self.mode!="live" else "engine_recorded")
        self.key=key; self.prefix=[]; self.last_cutoff=None; self.last_preview=None; self.failed=False
    def consume(self, view):
        """Process each newly completed minute in order after initial warmup.
        A batch received late is never backdated. Intermediate late prefixes
        are not published as fresh trading opportunities.
        """
        started=monotonic(); self.last_error=None
        try:
            if not view:
                self.block("awaiting_instrument"); return
            inst=validate_instrument(view["instrument"])
            if source_namespace(inst)!=("synthetic" if self.mode=="synthetic" else "projectx"):
                raise ValueError("mode_source_mismatch")
            cutoff=stamp(view["as_of_utc"])
            rows=view["completed"]; preview=view["provisional"]; feed=view["feed"]
            seed=view.get("snr_seed")
            if seed is not None and self.mode=="synthetic": raise ValueError("seed_provider_only")
            # A changed seed is a different SNR history: start a new warmup epoch.
            key=(view["generation"],inst["contract_id"],inst["rollover_id"],
                 None if seed is None else digest(seed))
            if self.key!=key:
                self.block("new_contract_warmup")
                self._new_engine(inst,key,feed["max_completed_age_seconds"])
            if not same_metadata(inst,self.engine.instrument): raise ValueError("metadata_changed")
            validate_candle_series(rows,inst,"1m",cutoff.isoformat())
            if len(rows)<len(self.prefix) or any(canonical_bytes(a)!=canonical_bytes(b)
                for a,b in zip(rows,self.prefix)):
                self.failed=True
                raise ValueError("prefix_changed_restart_required")
            if self.failed: raise ValueError("restart_required")
            diagnostic_only=diagnostic_only_feed(feed)
            if (feed["freshness"]!="fresh" or feed["connection"]!="connected") and not diagnostic_only:
                self.block(feed.get("reason") or "feed_unhealthy"); return
            if self.mode=="live":
                deadline=view.get("provider_expires_utc")
                if deadline is None or datetime.now(UTC)>=stamp(deadline):
                    self.block("trade_receipt_expired"); return
            if self.last_cutoff is not None and cutoff<=self.last_cutoff:
                return
            # On recovery, retain immutable history but do not advance a stale
            # scenario through a discontinuity. Warm up a separate dataset.
            if self.was_blocked and not diagnostic_only and self.engine is not None and self.last_cutoff is not None:
                prior=self.prefix
                self._new_engine(inst,key,feed['max_completed_age_seconds'])
                self.prefix=prior
            self.was_blocked=False
            if self.prefix and len(rows)==len(self.prefix) and preview==self.last_preview and not diagnostic_only:
                # A retained snapshot is not a new observation. Never renew its
                # lease or provider deadline; reevaluate at a minute boundary.
                # A07: PR39's seeded rule is an additional condition: a fresh
                # receipt does not make a seeded reading current after a new
                # completed bucket becomes due, even without a new provider bar.
                current=self.publication.get()
                actual=max(cutoff,datetime.now(UTC)) if self.mode=="live" else cutoff
                seeded_same_minute=(seed is None or (self.last_cutoff is not None
                    and actual.replace(second=0,microsecond=0)==self.last_cutoff.replace(second=0,microsecond=0)))
                if (current.get("bundle") and self.last_cutoff is not None and seeded_same_minute
                        and bucket(cutoff,1)==bucket(self.last_cutoff,1)
                        and current.get("display",{}).get("contextual_levels",{}).get("fresh")):
                    current_health=observation_feed(view,dict(as_of_utc=cutoff.isoformat(),
                        instrument=inst,last_completed_candle=rows[-1] if rows else None),mode=self.mode)
                    old_deadline=current.get("provider_expires_utc")
                    # If the original lease has expired, publish a newly
                    # validated snapshot rather than extending the old one.
                    live_valid=(self.mode!="live" or (old_deadline is not None
                        and datetime.now(UTC)<stamp(old_deadline)
                        and stamp(old_deadline)<=stamp(view["provider_expires_utc"])))
                    if (live_valid and current_health["freshness"]=="fresh"
                            and current_health["max_completed_age_seconds"]==current["bundle"]["snapshot"]["feed"]["max_completed_age_seconds"]
                            and (not rows or current_health["last_received_utc"] is not None
                                and stamp(current_health["last_received_utc"])>=stamp(rows[-1]["received_at_utc"]))):
                        return
            self.publication.updating(self.mode)
            counts=range(len(self.prefix)+1,len(rows)+1) if self.prefix else [len(rows)]
            if len(rows)==len(self.prefix): counts=[len(rows)]
            for count in counts:
                part=rows[:count]
                final=count==len(rows)
                # Use actual observation time for live batches, virtual clock
                # only for simulated observations. Distinct increasing receipt
                # cutoffs for equal-receipt batches are not fabricated: older
                # prefixes are consumed but not emitted as actionable history.
                at=(cutoff+timedelta(microseconds=count-(len(self.prefix)+1))) if self.mode!='live' and len(rows)>len(self.prefix) and self.prefix else cutoff
                if self.mode=='live': at=max(cutoff,datetime.now(UTC))
                if self.last_cutoff is not None and at<=self.last_cutoff:
                    raise ValueError('nonmonotonic_processing_clock')
                p=preview if final else None
                if p and stamp(p["close_utc"])<=at: p=None
                if diagnostic_only:
                    # Preserve a canonical NO ANALYSIS snapshot for stale, per-window
                    # diagnostics without relaxing the existing aggregation gap gate.
                    # The historical seed is never consulted for diagnostics.
                    from src.live_first_analysis import unavailable_snr
                    frames={tf:(part if tf=="1m" else []) for tf in TIMEFRAMES}
                    previews={tf:(p if tf=="1m" else None) for tf in TIMEFRAMES}
                    snr=dict(completed={tf:unavailable_snr(tf) for tf in TIMEFRAMES},
                             provisional={tf:None for tf in TIMEFRAMES},alignment=None)
                    snr_frames,seed_quality=frames,{"status":"observed_only"}
                else:
                    frames,previews,gaps=aggregate(part,p,inst,at.isoformat(),self.approved)
                    snr,snr_frames,seed_quality=runtime_snr(frames,previews,gaps,seed,inst,at.isoformat())
                ready=not diagnostic_only and all(r["availability"]=="available" for r in snr["completed"].values())
                # Nonfinal catch-up prefixes are not current market state.
                observation = observation_feed(view, dict(as_of_utc=at.isoformat(), instrument=inst,
                    last_completed_candle=part[-1] if part else None), mode=self.mode) if final else None
                connection="connected" if ready and final and observation["freshness"]=="fresh" else "disconnected"
                s=self.engine.update(part,as_of_utc=at.isoformat(),connection=connection,
                    provisional=p,signed_snr=snr['completed'],snr_instrument=inst,
                    analysis_at_utc=max(at,datetime.now(UTC)).isoformat(),
                    publication_clock=lambda:max(at,datetime.now(UTC)).isoformat())
                if s['feed']['freshness']!='fresh': snr['provisional']={k:None for k in TIMEFRAMES}
                s=validate_snapshot(s,expected_namespace=source_namespace(inst),
                    expected_analysis_origin=self.engine.analysis_origin)
                self.last_cutoff=at; self.processed+=1
                if final:
                    bundle=dict(snapshot=s,candles={k:v[-240:]+([previews[k]] if previews[k] else [])
                        for k,v in frames.items()},provisional_snr=snr["provisional"],snr_alignment=snr["alignment"] if s["feed"]["freshness"]=="fresh" else None,
                        processing_ms=(monotonic()-started)*1000)
                    # Warmup/gate/provider-feed state is display-only. It is published
                    # beside the bundle, never inside it, so the published bundle is
                    # exactly the recorded bundle (session storage protocol).
                    context_started=monotonic()
                    # The sidecar is derived from the full exact observed prefix and
                    # the observation feed, never the seed or the strategy-gated feed.
                    context=contextual_display(s,part,view,mode=self.mode,
                        sessions=self.sessions,approved=self.approved)
                    display=readiness(snr["completed"],snr_frames,context["market_feed"],ready)
                    # Preserve the exact existing display contract for unseeded/synthetic views.
                    if seed is not None:
                        display["snr_seed_quality"]=seed_quality
                    if seed_quality.get("historical_atr_only"):
                        for tf in TIMEFRAMES:
                            display["warmup"][tf]["completed_bars"]=len(frames[tf])
                    display["contextual_levels"]=context
                    display["contextual_processing_ms"]=(monotonic()-context_started)*1000
                    bundle["processing_ms"]=(monotonic()-started)*1000
                    if self.mode=="live":
                        deadline=view.get("provider_expires_utc")
                        now=datetime.now(UTC)
                        if deadline is None or now>=stamp(deadline):
                            self.block("trade_receipt_expired"); return
                        last=s["last_completed_candle"]; bound=context["market_feed"]["max_completed_age_seconds"]
                        if last is None or bound is None or (now-stamp(last["close_utc"])).total_seconds()>bound:
                            self.block("completed_bar_expired"); return
                    status="ready" if ready and s["feed"]["freshness"]=="fresh" and context["fresh"] else "warming_up_or_degraded"
                    self.publication.set(dict(mode=self.mode,status=status,bundle=bundle,display=display,
                        provider_expires_utc=view.get("provider_expires_utc") if self.mode=="live" else None))
                    if self.recorder: self.recorder.publish(deepcopy(bundle))
            self.prefix=list(rows); self.last_preview=deepcopy(preview)
            # A degraded diagnostic publication cannot carry a strategy thesis
            # into recovery. The ordinary recovery path resets the dataset.
            if diagnostic_only: self.was_blocked=True
        except Exception as exc:
            # Do not expose provider exceptions, raw events, or stale signals.
            self.last_error=str(exc) if self.mode!="live" else type(exc).__name__
            self.block("input_or_analysis_rejected:"+type(exc).__name__)
    def close(self):
        self.block("stopped")
        if self.recorder: self.recorder.close()
