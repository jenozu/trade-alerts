"""Phase 3: M03 and M05 on the shared market-data view. Read-only, informational.

M03 reuses the live runtime's validation, context-first snapshot, contextual
levels and premarket report. The full strategy never runs. M05 shows validated
SNR and session context only; setup confirmation is unavailable.
"""
from __future__ import annotations

from datetime import datetime, timezone

from src.live_first_analysis import ET, _phase
from src.live_first_runtime import Orchestrator, Publication
from src.premarket_refresh_service import PremarketRefresh
from src.premarket_scenario_report import HEADER_LABEL

# C01-policy-v1.0 residuals R1-R4: mandatory for a full setup, not yet defined.
WITHHELD = (
    ("R1", "Level significance, protected swing and dealing-range anchors (D04, D05, D28, D29)"),
    ("R2", "Delayed reclaim, level clusters, multi-candle displacement, OB/IFVG (D06–D10)"),
    ("R3", "Entry geometry, expiry, rearm and failed continuation (D09, D13, D14)"),
    ("R4", "Stop buffer, target merge/offset, minimum room/R, obstacle bypass (D15–D17)"),
)


class ContextOnlyRuntime(Orchestrator):
    """Publishes the context-first snapshot and never starts the strategy job."""

    def _submit(self, job):
        pass


def _current(value):
    """The live app's rule: original trade-receipt and completed-bar deadlines."""
    bundle = value.get("bundle")
    if not bundle:
        return True
    deadline = value.get("provider_expires_utc")
    last = bundle["snapshot"]["last_completed_candle"]
    now = datetime.now(timezone.utc)
    return not (deadline is None or last is None or now >= datetime.fromisoformat(deadline)
                or (now - datetime.fromisoformat(last["close_utc"])).total_seconds()
                > bundle["snapshot"]["feed"]["max_completed_age_seconds"])


def premarket_report(view, approved_gaps):
    """One on-demand report from one view. Fails closed with the rejecting reason."""
    publication = Publication()
    runtime = ContextOnlyRuntime("live", approved_gaps=approved_gaps,
                                 publication=publication, background_strategy=True)
    refresh = PremarketRefresh(clock=lambda: datetime.now(timezone.utc), is_current=_current,
                               expected_origin="engine_recorded")
    record, _ = refresh.request(None)
    runtime.consume(view)
    value = publication.get()
    refresh.tick(value)
    out = refresh.get(record["request_id"], value)
    report = out.get("scenario_report")
    if report is None:
        reason = out.get("last_rejection") or out.get("failure") or "no_publication"
        if value.get("bundle") is None:
            reason = f"no_publication:{value.get('status')}"
        return dict(label=HEADER_LABEL, reason=f"Premarket report unavailable ({reason}).",
                    sections=None, actionable=False)
    result = out["result"]
    return dict(report, premarket=dict(scope=result["report_scope"],
                                       strategy_analysis="not run",
                                       analysis_cutoff_utc=result["analysis_cutoff_utc"],
                                       trading_date=result["trading_date"]))


def monitor_context(m01_inputs, level_inputs, sessions_config):
    """M05 practice view: validated SNR and session context from the same bars."""
    from src.independent_chart_levels import calculate_chart_levels
    from src.signed_snr import build_multitimeframe_signed_snr
    snr = build_multitimeframe_signed_snr(**m01_inputs)
    levels = calculate_chart_levels(**level_inputs)
    current = levels["fresh"] is True
    as_of = datetime.fromisoformat(level_inputs["as_of_utc"].replace("Z", "+00:00"))
    local = as_of.astimezone(ET)
    return dict(
        state="SETUP CONFIRMATION UNAVAILABLE", entry_eligible=False, entry_activation=False,
        context_current=current,
        session=dict(trading_date=levels["trading_date"], phase=_phase(local, sessions_config),
                     time_et=local.strftime("%Y-%m-%d %H:%M ET"), manual_entry_window="09:30–10:30 ET",
                     in_manual_entry_window=current and "09:30" <= local.strftime("%H:%M") < "10:30"),
        snr=dict(completed=snr["completed"], alignment=snr["alignment"] if current else None),
        levels=[dict(label=x["label"], price=x["zone"]["lower"], status=x["status"])
                for x in levels["levels"]],
        level_coverage={name: report["status"] for name, report in levels["readiness"].items()},
        withheld=[dict(id=key, decision=text) for key, text in WITHHELD])
