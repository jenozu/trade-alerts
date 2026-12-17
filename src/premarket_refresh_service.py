"""B01: timestamped premarket refresh requests for the live-first runtime.

A refresh request is completed only by an analysis bundle that the runtime
published *after* the request (a different snapshot id from the one visible
when the request was accepted). Nothing is recomputed here: the result is a
read-only record of the canonical snapshot (cutoff, contract, readiness) with
wall-clock request and completion timestamps for B08 timing (M5/M6/M8).

Results never become actionable by themselves. Only the newest completed
result is "current"; every earlier one is labelled historical. A request that
sees no new validated bundle within the timeout fails explicitly instead of
promoting an older snapshot.
"""
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any, Callable, Mapping
from uuid import uuid4
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
SCHEDULE_ET = ((9, 25), (9, 28))
DEFAULT_TIMEOUT_SECONDS = 30.0
MAX_RESULTS = 50
SCHEMA_VERSION = "1.0.0"


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


class PremarketRefresh:
    def __init__(self, *, clock: Callable[[], datetime] | None = None,
                 timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
                 schedule_et=SCHEDULE_ET):
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._timeout = timedelta(seconds=timeout_seconds)
        self._schedule = tuple(schedule_et)
        self._lock = Lock()
        self._requests: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
        self._fired: set[tuple[str, str]] = set()
        self._current_id: str | None = None

    # -- requests -----------------------------------------------------------
    def request(self, publication_value: Mapping[str, Any] | None, *, trigger: str = "manual") -> dict[str, Any]:
        now = self._clock()
        bundle = (publication_value or {}).get("bundle")
        baseline = bundle["snapshot"].get("snapshot_id") if bundle else None
        record = dict(
            schema_version=SCHEMA_VERSION, request_id=uuid4().hex, trigger=trigger,
            status="pending", requested_utc=_iso(now),
            requested_et=now.astimezone(ET).isoformat(), completed_utc=None,
            latency_ms=None, baseline_snapshot_id=baseline, result=None, failure=None,
        )
        with self._lock:
            self._requests[record["request_id"]] = record
            while len(self._requests) > MAX_RESULTS:
                old_id, _ = self._requests.popitem(last=False)
                if old_id == self._current_id:
                    self._current_id = None
            return self._view(record)

    def tick(self, publication_value: Mapping[str, Any] | None) -> None:
        """Called by the runtime worker after each publication attempt."""
        now = self._clock()
        local = now.astimezone(ET)
        due = [f"scheduled_{h:02d}{m:02d}" for h, m in self._schedule
               if (local.hour, local.minute) >= (h, m) and (local.hour, local.minute) < (h, m + 2)
               and (local.date().isoformat(), f"{h:02d}{m:02d}") not in self._fired]
        for trigger in due:
            self._fired.add((local.date().isoformat(), trigger[-4:]))
            self.request(publication_value, trigger=trigger)
        value = publication_value or {}
        bundle = value.get("bundle")
        with self._lock:
            for record in self._requests.values():
                if record["status"] != "pending":
                    continue
                snapshot = bundle["snapshot"] if bundle else None
                if snapshot is not None and snapshot.get("snapshot_id") != record["baseline_snapshot_id"]:
                    self._complete(record, now, value, snapshot)
                elif now - datetime.fromisoformat(record["requested_utc"]) >= self._timeout:
                    record.update(status="failed", completed_utc=_iso(now),
                                  failure="no_new_validated_analysis:" + str(value.get("status", "unknown")))

    def _complete(self, record, now, value, snapshot) -> None:
        display = value.get("display") or {}
        gate = (display.get("analysis_gate") or {})
        instrument = snapshot.get("instrument") or {}
        requested = datetime.fromisoformat(record["requested_utc"])
        record.update(
            status="completed", completed_utc=_iso(now),
            latency_ms=round((now - requested).total_seconds() * 1000),
            result=dict(
                snapshot_id=snapshot.get("snapshot_id"),
                analysis_cutoff_utc=snapshot.get("as_of_utc"),
                analysis_at_utc=snapshot.get("analysis_at_utc"),
                runtime_status=value.get("status"),
                contract=dict(contract_id=instrument.get("contract_id"),
                              contract_name=instrument.get("contract_name"),
                              symbol=instrument.get("symbol")),
                readiness=dict(state=gate.get("state", "unknown"),
                               not_ready=list(gate.get("not_ready", []))),
                actionable=gate.get("state") == "ready" and value.get("status") == "ready",
            ),
        )
        self._current_id = record["request_id"]

    def _expire(self) -> None:
        """Apply the timeout on read too: a slow engine cycle must not keep a
        request pending past its deadline. Caller holds the lock."""
        now = self._clock()
        for record in self._requests.values():
            if record["status"] == "pending" and now - datetime.fromisoformat(record["requested_utc"]) >= self._timeout:
                record.update(status="failed", completed_utc=_iso(now), failure="no_new_validated_analysis:timeout")

    # -- reads --------------------------------------------------------------
    def _view(self, record) -> dict[str, Any]:
        out = dict(record)
        if record["status"] == "completed":
            out["historical"] = record["request_id"] != self._current_id
        return out

    def get(self, request_id: str) -> dict[str, Any] | None:
        with self._lock:
            self._expire()
            record = self._requests.get(request_id)
            return self._view(record) if record else None

    def summary(self) -> dict[str, Any]:
        with self._lock:
            self._expire()
            items = [self._view(r) for r in reversed(self._requests.values())]
            current = self._view(self._requests[self._current_id]) if self._current_id in self._requests else None
        return dict(schema_version=SCHEMA_VERSION, schedule_et=[f"{h:02d}:{m:02d}" for h, m in self._schedule],
                    current=current, requests=items)
