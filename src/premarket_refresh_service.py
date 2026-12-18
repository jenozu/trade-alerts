"""B01: manually requested, timestamped premarket refresh records.

A request is completed only by a publication that passes every check below,
evaluated with the canonical contract helpers (no timestamps are invented and
no publication lease is renewed):

* the request deadline has not passed (checked first);
* the publication carries a bundle and the runtime's own currency check
  (``is_current``; in live mode the same provider-receipt / completed-bar
  bound as ``/api/state``) passes;
* ``validate_snapshot`` accepts the snapshot with the runtime's own engine
  origin (``engine_recorded`` live, ``engine_reconstructed`` synthetic/mock);
* the snapshot was analysed causally after the request:
  ``analysis_at_utc >= requested_utc`` (the runtime stamps analysis time as
  ``max(cutoff, wall clock)``);
* when a snapshot was visible at request time, the new one continues the same
  session stream (``validate_snapshot_sequence``: same session, trading date
  and instrument identity, higher sequence, non-decreasing cutoff);
* the snapshot feed is connected and fresh.

B02: a report completed by a context-first snapshot (independent signed SNR
and observed context published before the full strategy finished) is labelled
``report_scope="partial_independent_context"`` with
``strategy_analysis="pending"``. It is never presented as a completed full
analysis and stays non-actionable like every report. A later full-strategy
revision does not change a completed report.

B03: on completion a scenario report (``scenario_report``) is built once from
that exact completing publication (snapshot, contextual sidecar, warmup SNR,
explicit expired/provisional flags) and frozen with the record. It is an
informational as-of report, never actionable, never rebuilt, never renews a
lease, and is exposed with ``historical=True`` once a newer report completes.

Reports are informational, timestamped as-of results and are always
non-actionable (``actionable`` is constant ``False``). They never carry a
"current" market status: current status belongs only to the independent
canonical publication (``/api/state``). A report never changes after
completion except to become ``historical`` once a newer report completes, so
an expired report can never be revived.
"""
from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any, Callable, Mapping
from uuid import uuid4

from src.live_contracts import (ContractError, identity, utc, validate_snapshot,
                                validate_snapshot_sequence)
from src.live_first_analysis import is_context_first
from src.premarket_scenario_wiring import report_from_publication

DEFAULT_TIMEOUT_SECONDS = 30.0
MAX_RESULTS = 50
SCHEMA_VERSION = "1.2.0"
ENGINE_ORIGIN = "engine_recorded"


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _bundle(value: Mapping[str, Any] | None):
    return (value or {}).get("bundle")


class PremarketRefresh:
    def __init__(self, *, clock: Callable[[], datetime] | None = None,
                 timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
                 is_current: Callable[[Mapping[str, Any]], bool] | None = None,
                 expected_origin: str = ENGINE_ORIGIN):
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._timeout = timedelta(seconds=timeout_seconds)
        self._is_current = is_current or (lambda value: True)
        self._origin = expected_origin
        self._lock = Lock()
        self._requests: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
        self._baselines: dict[str, dict[str, Any] | None] = {}
        self._latest_id: str | None = None

    def has_pending(self) -> bool:
        """True while a manual request awaits a qualifying publication (B02:
        the runtime then publishes independent context first)."""
        with self._lock:
            self._expire_locked()
            return any(r["status"] == "pending" for r in self._requests.values())

    # -- requests -----------------------------------------------------------
    def request(self, publication_value: Mapping[str, Any] | None, *, trigger: str = "manual") -> tuple[dict[str, Any], bool]:
        """Return (record, created). A pending request is reused, not duplicated."""
        with self._lock:
            self._expire_locked()
            for record in self._requests.values():
                if record["status"] == "pending":
                    return self._view(record, publication_value), False
            now = self._clock()
            bundle = _bundle(publication_value)
            baseline = bundle["snapshot"] if bundle else None
            record = dict(
                schema_version=SCHEMA_VERSION, request_id=uuid4().hex, trigger=trigger,
                status="pending", requested_utc=_iso(now),
                deadline_utc=_iso(now + self._timeout), completed_utc=None, latency_ms=None,
                baseline_snapshot_id=baseline.get("snapshot_id") if baseline else None,
                result=None, failure=None, last_rejection=None, scenario_report=None,
            )
            self._requests[record["request_id"]] = record
            self._baselines[record["request_id"]] = baseline
            while len(self._requests) > MAX_RESULTS:
                old_id, _ = self._requests.popitem(last=False)
                self._baselines.pop(old_id, None)
                if old_id == self._latest_id:
                    self._latest_id = None
            return self._view(record, publication_value), True

    def tick(self, publication_value: Mapping[str, Any] | None) -> None:
        """Called by the runtime worker after each publication attempt."""
        with self._lock:
            self._expire_locked()  # deadline first: a late publication cannot complete
            now = self._clock()
            for record in self._requests.values():
                if record["status"] != "pending":
                    continue
                reason = self._reject_reason(record, publication_value)
                if reason is None:
                    self._complete(record, now, publication_value)
                else:
                    record["last_rejection"] = reason

    def _reject_reason(self, record, value) -> str | None:
        bundle = _bundle(value)
        if not bundle:
            return "no_publication:" + str((value or {}).get("status", "unknown"))
        if not self._is_current(value):
            return "publication_not_current"
        try:
            snapshot = validate_snapshot(bundle["snapshot"], expected_analysis_origin=self._origin)
        except (ContractError, KeyError, TypeError, ValueError):
            return "snapshot_invalid"
        if utc(snapshot["analysis_at_utc"], "snapshot") < utc(record["requested_utc"], "request"):
            return "analysis_precedes_request"
        baseline = self._baselines.get(record["request_id"])
        if baseline is not None:
            if snapshot["snapshot_id"] == baseline["snapshot_id"]:
                return "no_new_snapshot"
            # B02: either snapshot may be a same-cutoff revision whose parent is
            # not in this two-item window (the producer validated that link).
            # Check stream continuity (session, trading date, contract, higher
            # sequence, monotonic cutoff/analysis time) on their own fields; a
            # candidate that revises the baseline keeps its full parent check.
            first = dict(baseline, revision=0, supersedes_id=None) if baseline["revision"] else baseline
            candidate = (dict(snapshot, revision=0, supersedes_id=None)
                         if snapshot["revision"] and snapshot["supersedes_id"] != baseline["snapshot_id"]
                         else snapshot)
            try:
                validate_snapshot_sequence([first, candidate])
            except ContractError:
                return "session_or_contract_changed"
        feed = snapshot["feed"]
        if feed["connection"] != "connected" or feed["freshness"] != "fresh":
            return "feed_not_fresh"
        return None

    def _complete(self, record, now, value) -> None:
        snapshot = value["bundle"]["snapshot"]
        gate = (value.get("display") or {}).get("analysis_gate") or {}
        instrument = snapshot["instrument"]
        requested = datetime.fromisoformat(record["requested_utc"])
        partial = is_context_first(snapshot)
        record.update(
            status="completed", completed_utc=_iso(now), last_rejection=None,
            latency_ms=round((now - requested).total_seconds() * 1000),
            result=dict(
                snapshot_id=snapshot["snapshot_id"], session_id=snapshot["session_id"],
                sequence=snapshot["sequence"], trading_date=snapshot["session_et"]["trading_date"],
                analysis_cutoff_utc=snapshot["as_of_utc"], analysis_at_utc=snapshot["analysis_at_utc"],
                runtime_status_at_completion=value.get("status"),
                contract=dict(symbol=instrument["symbol"], contract_id=instrument["contract_id"],
                              contract_name=instrument["contract_name"], rollover_id=instrument["rollover_id"]),
                contract_identity=list(identity(instrument)),
                readiness=dict(state=gate.get("state", "unknown"), not_ready=list(gate.get("not_ready", []))),
                report_scope="partial_independent_context" if partial else "full_analysis",
                strategy_analysis="pending" if partial else "completed",
                setup_state=snapshot["setup_state"],
            ),
        )
        baseline = self._baselines.get(record["request_id"])
        expected = (baseline or snapshot)["instrument"]
        record["scenario_report"] = report_from_publication(self._view(record), value, expected)
        self._latest_id = record["request_id"]

    def _expire_locked(self) -> None:
        now = self._clock()
        for record in self._requests.values():
            if record["status"] == "pending" and now >= datetime.fromisoformat(record["deadline_utc"]):
                record.update(status="failed", completed_utc=_iso(now),
                              failure="timeout:" + (record["last_rejection"] or "no_publication"))

    # -- reads --------------------------------------------------------------
    def _view(self, record, value=None) -> dict[str, Any]:
        out = dict(record)
        out["result"] = dict(record["result"]) if record["result"] else None
        out["historical"] = record["status"] == "completed" and record["request_id"] != self._latest_id
        out["actionable"] = False  # informational as-of report; never actionable
        if record.get("scenario_report") is not None:
            out["scenario_report"] = deepcopy(record["scenario_report"])
            out["scenario_report"]["historical"] = out["historical"]
        return out

    def get(self, request_id: str, publication_value: Mapping[str, Any] | None) -> dict[str, Any] | None:
        with self._lock:
            self._expire_locked()
            record = self._requests.get(request_id)
            return self._view(record, publication_value) if record else None

    def summary(self, publication_value: Mapping[str, Any] | None) -> dict[str, Any]:
        with self._lock:
            self._expire_locked()
            items = [self._view(r, publication_value) for r in reversed(self._requests.values())]
        latest = next((r for r in items if r["status"] == "completed" and not r["historical"]), None)
        return dict(schema_version=SCHEMA_VERSION, scheduled=False, latest=latest, requests=items)
