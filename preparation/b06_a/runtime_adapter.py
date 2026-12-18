"""Disabled, in-process B02 -> B06-A schema-v2 projection. Synthetic-only, no socket.

Only an atomically read, current, validated canonical B02 publication can be
projected. A report, workspace/history file, provisional candle or stale copy
cannot mint authority. Real provider identity is rejected unconditionally.
"""
from datetime import timedelta
from copy import deepcopy
from time import monotonic
from src.live_contracts import (utc, validate_snapshot, validate_instrument,
                                validate_drawing, stable_drawing_id)
from preparation.b06_a.producer import validate_projection

PAIR_NAMES = {
    "previous_day": ("prior-day", ("pdh", "pdl")),
    "london": ("london", ("london_high", "london_low")),
    "overnight": ("overnight", ("overnight_high", "overnight_low")),
    "premarket": ("premarket", ("pmh", "pml")),
}
STRUCTURAL = ("support", "resistance", "liquidity")


def ms(value):
    """Floor UTC timestamps to integer milliseconds; never round up a deadline."""
    if isinstance(value, str):
        value = utc(value, "projection.clock")
    return (value.toordinal() - 719163) * 86400000 + (
        value.hour * 3600000 + value.minute * 60000 +
        value.second * 1000 + value.microsecond // 1000)


def identity_for(value):
    s = validate_snapshot(value)
    inst = validate_instrument(s["instrument"])
    if inst["symbol"] != "MNQ" or inst["data_source"] != "synthetic" or inst["metadata_verified"] is not False:
        raise ValueError("SYNTHETIC_ONLY")
    return dict(symbol=inst["symbol"], namespace="synthetic", data_source="synthetic",
                metadata_verified=False, contract=inst["contract_name"],
                contract_id=inst["contract_id"], rollover_id=inst["rollover_id"],
                session_id=s["session_id"], trading_date=s["session_et"]["trading_date"])


def project_frozen(value, *, original, now_ms):
    """Pure mapper. Original is the already-issued server lease, not a new lease.

    Synthetic observation feed supplies the existing max-completed-age bound
    for both completed evidence and receipt; this is NOT a real provider TTL.
    Caller must separately enforce the monotonic server deadline.
    """
    if value.get("mode") != "synthetic" or value.get("status") not in (
            "context_ready_analysis_pending", "ready") or not value.get("bundle"):
        raise ValueError("NOT_CURRENT_CONTEXT")
    if set(original) != {"issuedAt", "serverLeaseExpiresAt", "monotonicDeadline"}:
        raise ValueError("ORIGINAL_LEASE")
    s = validate_snapshot(value["bundle"]["snapshot"], expected_namespace="synthetic")
    ctx = value.get("display", {}).get("contextual_levels")
    if not isinstance(ctx, dict) or ctx.get("fresh") is not True:
        raise ValueError("STALE_CONTEXT")
    inst = s["instrument"]
    if (ctx.get("snapshot_id") != s["snapshot_id"] or
            ctx.get("session_id") != s["session_id"] or
            ctx.get("as_of_utc") != s["as_of_utc"] or
            ctx.get("instrument") != inst or
            ctx.get("trading_date") != s["session_et"]["trading_date"] or
            ctx.get("market_feed", {}).get("freshness") != "fresh"):
        raise ValueError("CONTEXT_MISMATCH")
    stage = value.get("display", {}).get("analysis_stage")
    if value["status"] == "context_ready_analysis_pending":
        if stage != "context_first" or s["revision"] != 0 or s["setup_state"] != "NO ANALYSIS":
            raise ValueError("CONTEXT_REVISION")
    elif stage != "full":
        raise ValueError("UNVALIDATED_FULL_STAGE")
    if (value.get("publication_issued_utc") is None or
            value.get("publication_expires_utc") is None or
            ms(value["publication_issued_utc"]) != original["issuedAt"] or
            ms(value["publication_expires_utc"]) != original["serverLeaseExpiresAt"] or
            original["serverLeaseExpiresAt"] - original["issuedAt"] > 20000):
        raise ValueError("ORIGINAL_LEASE")
    feed = ctx["market_feed"]
    receipt = feed.get("last_received_utc")
    last = s["last_completed_candle"]
    bound = feed.get("max_completed_age_seconds")
    if (not receipt or not last or type(bound) not in (int, float) or
            bound <= 0 or bound > 3600 or feed.get("connection") != "connected"):
        raise ValueError("MISSING_CAUSAL_EVIDENCE")
    provider_at, completed_at = ms(receipt), ms(last["close_utc"])
    if completed_at > provider_at or provider_at > ms(s["as_of_utc"]):
        raise ValueError("OBSERVATION_ORDER")
    # Both synthetic ceilings are derived from verified feed observation age.
    # The full original expiry remains the minimum, never a new publication TTL.
    provider_expires = provider_at + int(bound * 1000)
    completed_expires = completed_at + int(bound * 1000)
    if now_ms >= min(original["serverLeaseExpiresAt"], provider_expires, completed_expires):
        raise ValueError("EXPIRED")
    drawing_entries = ctx.get("entries")
    if not isinstance(drawing_entries, list):
        raise ValueError("MISSING_CONTEXT")
    seen = set()
    readiness, lines, states, unavailable = {}, [], {}, []
    for old, (category, labels) in PAIR_NAMES.items():
        report = ctx.get("readiness", {}).get(old)
        if not isinstance(report, dict) or report.get("status") not in ("final", "developing", "unavailable"):
            raise ValueError("READINESS")
        status = report["status"]
        expected, observed, missing = (report.get(k) for k in
                                       ("expected_minutes", "observed_minutes", "missing_minutes"))
        if not all(type(k) is int and k >= 0 for k in (expected, observed, missing)):
            raise ValueError("READINESS")
        readiness[category] = dict(status=status, expected=expected, observed=observed, missing=missing)
        matches = [e for e in drawing_entries if
                   e.get("category") == "levels" and e.get("level", {}).get("label") in labels]
        if status == "unavailable":
            if matches: raise ValueError("UNAVAILABLE_PAIR")
            unavailable.append(category)
            continue
        if {e["level"]["label"] for e in matches} != set(labels) or len(matches) != 2:
            raise ValueError("INCOMPLETE_PAIR")
        for label in labels:
            e = next(x for x in matches if x["level"]["label"] == label)
            level, d = e["level"], e["drawing"]
            validate_drawing(d, inst, s["as_of_utc"])
            if (level.get("status") != status or d["scenario_id"] is not None or
                    d["status"] != "active" or d["type"] != "horizontal_line" or
                    d["zone"]["lower"] != d["zone"]["upper"] or
                    d["id"] != stable_drawing_id(inst, s["session_id"], level["id"], d["type"])):
                raise ValueError("UNVALIDATED_DRAWING")
            if d["id"] in seen: raise ValueError("DUPLICATE_DRAWING")
            seen.add(d["id"])
            line = dict(id=d["id"], category=category,
                        label=label + (" developing" if status == "developing" else ""),
                        price=d["zone"]["lower"], color="#d4af37", width=2,
                        style=2 if status == "developing" else 0)
            lines.append(line)
            states[d["id"]] = status
    if {e["drawing"]["id"] for e in drawing_entries if e.get("category") == "levels"} != seen:
        raise ValueError("UNVALIDATED_EXTRA_LEVEL")
    # Structural authority is NEVER inferred from SNR, reports or unfinished analysis.
    # Until an exact validated structural selection is separately accepted, mark unavailable.
    unavailable += list(STRUCTURAL)
    meta = dict(identity_for(s), snapshot_id=s["snapshot_id"], asOf=ms(s["as_of_utc"]),
                analysisAt=ms(s["analysis_at_utc"]), sequence=s["sequence"],
                revision=s["revision"], supersedes_id=s["supersedes_id"],
                providerObservedAt=provider_at, completedAt=completed_at,
                providerExpiresAt=provider_expires, completedExpiresAt=completed_expires)
    p = dict(kind="canonical_context", status=value["status"], meta=meta,
             lines=lines, states=states, unavailable=unavailable,
             unsupported_zones=[], readiness=readiness)
    validate_projection(p, identity_for(s))
    return p


class ContextualProjectionBridge:
    """Explicit harness-only bridge. Never installed by app startup or HTTP."""

    def __init__(self, orchestrator, producer, *, clock_ms=None):
        if orchestrator.mode != "synthetic" or producer._identity["namespace"] != "synthetic":
            raise ValueError("SYNTHETIC_ONLY")
        self.runtime, self.producer = orchestrator, producer
        self.snapshot_id = None
        self._attached = False
        self._clock_ms = clock_ms or (lambda: ms(__import__("datetime").datetime.now(__import__("datetime").timezone.utc)))

    def attach(self):
        """Explicit in-process synthetic installation; no HTTP, provider or app activation."""
        with self.runtime.writer:
            if self._attached:
                raise ValueError("BRIDGE_ALREADY_ATTACHED")
            prior = self.runtime.on_publish
            def on_published(value):
                try:
                    self.capture()
                finally:
                    prior(value)
            self.runtime.on_publish = on_published
            self._attached = True
            return self.capture()

    def capture(self):
        with self.runtime.writer:
            p = self.runtime.publication
            value = p.get()
            if value.get("bundle") is None:
                self.snapshot_id = None
                self.producer.invalidate("blocked")
                return False
            snap = value["bundle"]["snapshot"]
            if snap["snapshot_id"] == self.snapshot_id:
                # A repeated read cannot renew a lease or advance an event.
                return True
            original = dict(issuedAt=ms(p.issued_utc), serverLeaseExpiresAt=ms(p.expires_utc),
                            monotonicDeadline=int((p.at + p.lease) * 1000))
            try:
                projection = project_frozen(value, original=original,
                                            now_ms=self._clock_ms())
                if identity_for(snap) != self.producer._identity:
                    raise ValueError("IDENTITY")
                self.producer.commit_fixture(projection, original=original if snap["revision"] == 0 else None)
            except (ValueError, KeyError, TypeError, OverflowError):
                self.snapshot_id = None
                self.producer.invalidate("blocked")
                return False
            self.snapshot_id = snap["snapshot_id"]
            return True

    def invalidate(self):
        with self.runtime.writer:
            self.snapshot_id = None
            self.producer.invalidate("invalidated")
