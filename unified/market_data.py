"""Phase 2 shared, read-only market-data service for the unified app.

One service instance owns the market inputs consumed by M01 (six-timeframe
signed SNR) and M02/M04 (session levels / drawings). Consumers receive detached
deep copies; nothing here can place, modify or cancel orders.

Sources
-------
synthetic            Default. Exactly the fixture inputs the accepted standalone
                     M01/M02 tools use, so synthetic results are unchanged.
projectx-practice    Prepared, NOT activated by default. Reuses the existing
                     read-only ProjectX adapter (src.live_projectx) with
                     live=False (practice). The provider is only contacted after
                     activate() is called with the exact ACTIVATION_PHRASE; the
                     shipped launchers never do that.
"""
from __future__ import annotations

from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from itertools import count
from pathlib import Path
import sys
import time
from threading import Event, Lock, Thread

import yaml

ROOT = Path(__file__).resolve().parents[1]
# The live runtime imports legacy top-level modules (data_clock, structure,
# sessions) from src/, as pytest.ini's pythonpath does. Mirror that here so the
# launcher (python -m unified.server) behaves like the tested environment.
if str(ROOT / "src") not in sys.path:
    sys.path.append(str(ROOT / "src"))
SOURCES = ("synthetic", "projectx-practice")
CONSUMERS = ("M01", "M02", "M03", "M04", "M05")
ACTIVATION_PHRASE = "ACTIVATE-PROJECTX-PRACTICE-READ-ONLY"
MINUTE = timedelta(minutes=1)
# 7 days: the previous RTH session is complete on a Monday, and 4h SNR has enough bars.
PRACTICE_SETTINGS = dict(warmup_days=7, minimum_bars=600)
# Holiday closures go through the B02 gate (src.cme_calendar). Nothing is approved
# until the owner types this phrase; the approval lasts for that process only.
HOLIDAY_APPROVAL_PHRASE = "APPROVE-HOLIDAY-CLOSURES"
HOLIDAY_NAMES = ("christmas", "new_year")
HOLIDAY_CONTRACT = "CON.F.US.MNQ.H27"
# The New Year closure leaves the 7-day warmup window on 2027-01-10.
HOLIDAY_VALID_UNTIL = datetime(2027, 1, 11, 23, tzinfo=timezone.utc)


class MarketDataUnavailable(RuntimeError):
    """Sanitized, fixed-code unavailability (never provider text or secrets)."""


def _synthetic_m01():
    from tests.test_signed_snr import bars, halts, instrument, TIMEFRAMES
    rows = {tf: bars(tf, step=1) for tf in TIMEFRAMES}
    return dict(candles_by_timeframe=rows, instrument=instrument(),
                as_of_utc=rows["4h"][-1]["close_utc"],
                known_closed_gaps_by_timeframe={"4h": halts(rows["4h"])})


def _synthetic_m02():
    from tests.test_independent_chart_levels import minutes, fresh, et, INST, CONFIG
    cutoff = "2026-12-14T09:30"
    rows = (minutes("2026-12-11T09:30", "2026-12-11T16:00")
            + minutes("2026-12-13T18:00", cutoff))
    return dict(candles=rows, instrument=INST, session_id="standalone-demo",
                as_of_utc=et(cutoff).isoformat(), sessions_config=CONFIG,
                feed=fresh(cutoff, rows))


def holiday_intervals():
    """The exact B02 candidate intervals offered to the owner, (name, start, end)."""
    from src.cme_calendar import CANDIDATES
    return tuple((name, *map(datetime.fromisoformat, CANDIDATES[name])) for name in HOLIDAY_NAMES)


def scheduled_closures(rows, instrument, cutoff, holidays=()):
    """Classify only gaps in which every regularly scheduled CME minute lies inside
    an owner-approved holiday interval (with none approved: daily halt and weekend
    only). Anything else stays unclassified and is rejected."""
    from src.live_contracts import validate_candle_series, is_scheduled_trading_minute, utc
    approved = []
    for a, b in validate_candle_series(rows, instrument, "1m", cutoff):
        t, end = utc(a, "gap"), utc(b, "gap")
        scheduled = False
        while t < end:
            if is_scheduled_trading_minute(t) and not any(lo <= t < hi for lo, hi in holidays):
                scheduled = True
                break
            t += MINUTE
        if not scheduled:
            approved.append((a, b))
    return tuple(approved)


def holidays_for(calendar, view):
    """Approved live-scope closures for this view's exact contract and cutoff."""
    if calendar is None:
        return ()
    return calendar.permitted_closures(view["instrument"].get("contract_id"), "live",
                                       datetime.fromisoformat(view["as_of_utc"].replace("Z", "+00:00")))


def _closures_for(view, calendar):
    if not view or not view.get("completed"):
        raise MarketDataUnavailable("no_completed_history")
    return scheduled_closures(view["completed"], view["instrument"], view["as_of_utc"],
                              holidays_for(calendar, view))


def level_inputs(view, sessions_config, calendar=None, approved=None):
    """M02/M04 inputs: 1m bars only. The same base-gap rule as aggregation
    applies, without building M01's higher timeframes on every level request."""
    from src.live_contracts import validate_candle_series
    if approved is None:
        approved = _closures_for(view, calendar)
    cutoff, inst, rows = view["as_of_utc"], view["instrument"], view["completed"]
    try:
        gaps = validate_candle_series(rows, inst, "1m", cutoff)
    except ValueError:
        raise MarketDataUnavailable("unclassified_history_gap") from None
    if set(gaps) - set(approved):
        raise MarketDataUnavailable("unclassified_history_gap")
    return dict(candles=rows, instrument=inst,
                session_id=f"practice-{inst.get('contract_id', 'MNQ')}", as_of_utc=cutoff,
                sessions_config=sessions_config, feed=view["feed"], approved_closures=approved)


def snr_inputs(view, calendar=None, approved=None):
    """M01 inputs, reusing the validated live aggregation and SNR seeding."""
    from src.live_first_runtime import aggregate, seed_inputs, expected_observed_opens
    from src.live_contracts import TIMEFRAMES
    if approved is None:
        approved = _closures_for(view, calendar)
    cutoff, inst = view["as_of_utc"], view["instrument"]
    rows, preview = view["completed"], view.get("provisional")
    try:
        frames, previews, gaps = aggregate(rows, preview, inst, cutoff, approved)
    except ValueError:
        raise MarketDataUnavailable("unclassified_history_gap") from None
    seed, quality = view.get("snr_seed"), {"status": "observed_only"}
    inputs, allowed, expected = frames, gaps, {}
    if seed is not None:
        try:
            inputs, allowed = seed_inputs(frames, gaps, seed, inst, cutoff)
            expected = expected_observed_opens(seed, cutoff)
            quality = {"status": "seeded"}
        except (ValueError, KeyError, TypeError):
            inputs, allowed, quality = frames, gaps, {"status": "seed_rejected_observed_only"}
    m01 = dict(candles_by_timeframe=inputs, instrument=inst, as_of_utc=cutoff,
               provisional_by_timeframe={tf: v for tf, v in previews.items()
                                         if v is not None and not expected},
               known_closed_gaps_by_timeframe={tf: list(v) for tf, v in allowed.items()
                                               if tf in TIMEFRAMES},
               expected_completed_open_by_timeframe=expected)
    return m01, quality


def inputs_from_view(view, sessions_config, calendar=None):
    """Map one detached ConnectionManager.view() onto M01 and M02 inputs."""
    approved = _closures_for(view, calendar)
    m01, quality = snr_inputs(view, calendar, approved)
    return m01, level_inputs(view, sessions_config, calendar, approved), quality


class MarketDataService:
    """Single owner of shared read-only market inputs for M01/M02/M04."""

    def __init__(self, source="synthetic", *, manager_factory=None, step_interval=0.25):
        if source not in SOURCES:
            raise ValueError(f"source must be one of {SOURCES}")
        self.source = source
        self._lock = Lock()
        self._factory = manager_factory
        self._interval = step_interval
        self._manager = None
        self._thread = None
        self._stop = Event()
        self._activated = False
        self._reason = None if source == "synthetic" else "prepared_not_activated"
        self._sessions = yaml.safe_load((ROOT / "config" / "sessions.yaml").read_text())
        self._synthetic = None
        self._calendar = None
        self._ticket = count(1)
        self._flight = {module: Lock() for module in CONSUMERS}
        self._latest = {}

    # ---- lifecycle -------------------------------------------------------
    def approve_holidays(self, phrase, *, approved_on=None):
        """Record the owner's approval of the holiday intervals for this process."""
        from src.cme_calendar import Approval, ReviewedCalendar
        if self.source != "projectx-practice":
            raise MarketDataUnavailable("activation_not_applicable")
        if phrase != HOLIDAY_APPROVAL_PHRASE:
            raise MarketDataUnavailable("holiday_approval_phrase_required")
        approved_on = approved_on or datetime.now(timezone.utc).date()
        approval = Approval(contract_id=HOLIDAY_CONTRACT, scope="live",
                            intervals=tuple((a, b) for _, a, b in holiday_intervals()),
                            approved_by="owner (typed at launch)", approved_on=approved_on,
                            valid_until=HOLIDAY_VALID_UNTIL, revalidated=True)
        with self._lock:
            self._calendar = ReviewedCalendar(enabled=True, approvals=(approval,))

    def activate(self, phrase):
        """Start the practice read-only feed. Requires the exact phrase."""
        if self.source != "projectx-practice":
            raise MarketDataUnavailable("activation_not_applicable")
        if phrase != ACTIVATION_PHRASE:
            raise MarketDataUnavailable("activation_phrase_required")
        with self._lock:
            if self._activated:
                return self.status()
            factory = self._factory or _practice_manager
            try:
                self._manager = factory()
            except Exception:
                self._reason = "credentials_or_adapter_unavailable"
                raise MarketDataUnavailable(self._reason) from None
            self._activated, self._reason = True, "starting"
            self._thread = Thread(target=self._run, name="projectx-practice-feed", daemon=True)
            self._thread.start()
        return self.status()

    def _run(self):
        # A manager with its own lock guards only its store, so never hold ours
        # across step(): it waits on the websocket and on rate-limited REST calls.
        guard = nullcontext() if getattr(self._manager, "lock", None) else self._lock
        while not self._stop.is_set():
            connected = False
            with guard:
                try:
                    # step() handles one hub event, so drain in short batches; a fixed
                    # sleep per event falls behind a busy market and goes stale.
                    until = time.monotonic() + 0.05
                    while time.monotonic() < until and not self._stop.is_set():
                        self._manager.step()
                        diag = self._manager.diagnostics()
                        connected = diag.get("connection") == "connected"
                        self._reason = diag.get("reason")
                        if not connected:
                            break
                except Exception:
                    self._reason = "connection_or_data_error"
            # Always yield so module calculations can take the lock.
            self._stop.wait(0.005 if connected else self._interval)

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        if self._manager is not None:
            try:
                self._manager.close()
            except Exception:
                pass

    def _view(self):
        """Current view, with regularly scheduled halts/weekends classified first so
        they do not degrade feed health. Any other gap still does."""
        with getattr(self._manager, "lock", None) or nullcontext():
            view = self._manager.view()
            store = getattr(self._manager, "store", None)
            if view and store is not None:
                closures = set(scheduled_closures(view["completed"], view["instrument"],
                                                  view["as_of_utc"],
                                                  holidays_for(self._calendar, view)))
                if closures - set(store.known_closed_gaps):
                    store.known_closed_gaps.update(closures)
                    view = self._manager.view()
            return view

    def _analysis_view(self):
        """View plus the live app's trade-receipt deadline, read under one lock."""
        if not self._activated:
            raise MarketDataUnavailable("prepared_not_activated")
        with self._lock, getattr(self._manager, "lock", None) or nullcontext():
            view = self._view()
            calendar = self._calendar
            store = getattr(self._manager, "store", None)
            if view and store is not None:
                clocks = (store.last_event, store.last_trade, store.last_trade_time)
                view["provider_expires_utc"] = (
                    (min(clocks) + timedelta(seconds=self._manager.receipt_age)).isoformat()
                    if all(clocks) else None)
        return view, calendar

    # ---- read API ----------------------------------------------------------
    def status(self):
        diag = None
        if self._manager is not None:
            try:
                diag = self._manager.diagnostics()
            except Exception:
                diag = None
        return dict(source=self.source, read_only=True, orders_enabled=False,
                    provider_enabled=self.source != "synthetic",
                    provider_activated=self._activated,
                    consumers=list(CONSUMERS), reason=self._reason,
                    holiday_closures_approved=self._calendar is not None,
                    connection=(diag or {}).get("connection"),
                    completed_count=(diag or {}).get("completed_count"))

    def inputs(self, module):
        """Detached input payload for a consumer module."""
        if module not in ("M01", "M02", "M04"):
            raise ValueError("module has no calculation payload")
        if self.source == "synthetic":
            with self._lock:
                if self._synthetic is None:
                    self._synthetic = dict(M01=_synthetic_m01(), M02=_synthetic_m02())
                data = self._synthetic["M01" if module == "M01" else "M02"]
                return deepcopy(data), {"status": "synthetic"}
        if not self._activated:
            raise MarketDataUnavailable("prepared_not_activated")
        with self._lock:
            view = self._view()
            calendar = self._calendar
        if module == "M01":
            return snr_inputs(view, calendar)
        return level_inputs(view, self._sessions, calendar), {"status": "observed_only"}

    def calculate(self, module):
        """One calculation per module at a time. Requests that arrive during one
        share the next, so no request gets data older than itself."""
        if module not in CONSUMERS:
            raise ValueError("module is not a market-data consumer")
        arrived = next(self._ticket)
        with self._flight[module]:
            started, result, error = self._latest.get(module, (0, None, None))
            if started < arrived:
                started, result, error = next(self._ticket), None, None
                try:
                    result = self._compute(module)
                except Exception as exc:
                    error = exc
                self._latest[module] = (started, result, error)
        if error is not None:
            raise error.with_traceback(None)
        return deepcopy(result)

    def _compute(self, module):
        from standalone.tools import calculate
        if module in ("M03", "M05"):
            return self._compute_analysis(module)
        payload, quality = self.inputs(module)
        result = calculate(module, payload)
        result = dict(result) if isinstance(result, dict) else {"result": result}
        result["market_data"] = dict(source=self.source, quality=quality,
                                     as_of_utc=payload["as_of_utc"])
        return result


    def _compute_analysis(self, module):
        if self.source == "synthetic":
            if module == "M05":
                raise MarketDataUnavailable("activation_not_applicable")
            from standalone.tools import calculate
            return calculate("M03")  # unchanged fixture report
        from unified.analysis_views import monitor_context, premarket_report
        view, calendar = self._analysis_view()
        approved = _closures_for(view, calendar)
        levels = level_inputs(view, self._sessions, calendar, approved)  # same gap rule
        if module == "M03":
            result, quality = premarket_report(view, approved), {"status": "observed_only"}
        else:
            m01, quality = snr_inputs(view, calendar, approved)
            result = monitor_context(m01, levels, self._sessions)
        result["market_data"] = dict(source=self.source, quality=quality,
                                     as_of_utc=view["as_of_utc"])
        return result


def _practice_manager():
    """Existing read-only adapter, practice (live=False). Credentials from .env."""
    from src.live_projectx import local_manager
    return local_manager(live=False, **PRACTICE_SETTINGS)
