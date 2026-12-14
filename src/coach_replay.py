"""Optional adapter for PR #32. No imports of replay on core coach startup."""
from collections import Counter
from copy import deepcopy

from .coach_education import explain_snapshot
from .session_storage import decode, stamp, now


def require(ok,message):
    if not ok:
        raise ValueError(message)


def _preflight(coach, practice, reveal_future):
    # Imported only when a caller explicitly uses the optional backend.
    from .blind_practice import BlindPractice
    require(isinstance(practice,BlindPractice) and practice.storage is coach.storage,
            "attempt must belong to this local storage")
    require(reveal_future is True and practice.view()["mode"]=="review",
            "explicit post-practice review required")
    row=coach.storage._one("SELECT max(n) FROM replay_checkpoints_v1 WHERE attempt=?",
                           (practice.attempt_id,))
    require(row[0]==practice._checkpoint,"stale attempt; reopen")


def review_attempt(coach, practice, *, reveal_future=False):
    """Post-practice only. Explicit reveal permanently locks new decisions.

    Journal cutoff is review wall clock; historical decision evidence is
    separately bounded by replay event sequence and cursor. Never call this
    endpoint as part of a blind/guided projection.
    """
    with coach.storage._mutex:
        _preflight(coach,practice,reveal_future)
        result=practice.review(reveal_future=True,reveal_actual=False)
        feedback=result["practice_hindsight"]
        state=practice._state
        aid=practice.attempt_id
        require(feedback["attempt_id"]==aid and state["hindsight"],"review lock missing")
        # PR32 does not expose reveal history publicly; pinned read-only seam.
        checkpoints=coach.storage._db.execute(
            "SELECT * FROM replay_checkpoints_v1 WHERE attempt=? ORDER BY n",(aid,)).fetchall()
        reveals=[]
        prev_mode=None
        for row in checkpoints:
            s=decode(row)
            require(s["attempt"]==aid and s["session"]==state["session"] and
                    s["dataset"]==state["dataset"],"checkpoint identity mismatch")
            if s["action"]=="analysis_reveal" or (s["action"]=="mode" and
                s["mode"] in ("guided","review") and s["mode"]!=prev_mode):
                snap=coach.storage.latest_snapshot_at(s["session"],s["cursor"][0],
                                                       through_sequence=s["cursor"][1])
                reveals.append(dict(checkpoint=row["n"],kind=s["action"],mode=s["mode"],
                    cursor=s["cursor"],snapshot_id=snap["snapshot_id"] if snap else None,
                    limitation="Exposure enabled, not proof the user viewed or read analysis."))
            prev_mode=s["mode"]
        decisions=[]
        for x in result["decision_time_comparison"]:
            d=x["decision"]; snap=x["analysis"]
            if snap:
                require(snap["snapshot_id"]==d["snapshot_id"] and
                        stamp(snap["as_of_utc"])<=stamp(d["at"]) and
                        stamp(snap["analysis_at_utc"])<=stamp(d["at"]),
                        "future or mismatched replay snapshot")
            else:
                require(d["snapshot_id"] is None,"missing replay snapshot")
            decisions.append(dict(decision=d,analysis=snap,
                exposure="assisted" if d["assisted"] else "independent",
                analysis_shown=d["analysis_shown"],user_viewed=None,
                education=explain_snapshot(snap,phase="decision_time")))
        cutoff=stamp(now())
        trade=feedback["trade"]
        review=None
        if trade:
            require(trade["category"]=="replay" and trade["trade_id"]==state["trade_id"],
                    "not this attempt's replay trade")
            # The replay adapter must not certify a manually added journal fill
            # as a simulator-produced fill. Check its recorded event identity
            # and the original attempt's simulated high-water mark.
            for f in trade["fills"]:
                prov=f.get("provenance")
                require(isinstance(prov,dict) and prov.get("source")=="synthetic_replay"
                        and f["fill_id"].startswith(aid+":fill:")
                        and type(prov.get("sequence")) is int,
                        "unverified simulator fill provenance")
                require((stamp(f["executed_at"]),prov["sequence"])<=tuple(state["highwater"]),
                        "simulated fill beyond attempt frontier")
                events=coach.storage.events_at(state["session"],f["executed_at"],
                                                through_sequence=prov["sequence"])
                require(any(e["event_id"]==prov.get("event_id") and e["sequence"]==prov["sequence"]
                            and e["kind"]=="candle" and stamp(e["available_at_utc"])==stamp(f["executed_at"])
                            for e in events),"unresolved simulator fill event")
            review=coach.trade_review(trade["trade_id"],category="replay",cutoff_utc=cutoff)
            # Explicit original practice plan was created before simulated orders,
            # despite journal wall-clock timestamp being later than market time.
            plan=next((d for d in decisions if d["decision"]["kind"]=="plan"),None)
            if plan:
                metrics=review["outcome"]["metrics"]
                from decimal import Decimal
                comparisons={
                    "position_size":(metrics["peak_position_quantity"],trade["plan"]["quantity"]),
                    "opening_risk":(metrics["actual_opening_risk_at_original_stop_usd"],
                                    metrics["initial_planned_risk_usd"])}
                for assess in review["execution_review"]["assessments"]:
                    k=assess["rule_id"]
                    if k not in comparisons or not trade["fills"]:
                        continue
                    observed,planned=comparisons[k]
                    if observed is None or planned is None:
                        continue
                    assess["status"]="CONFIRMED DEVIATION" if Decimal(str(observed))>Decimal(str(planned)) else "CONSISTENT WITH PLAN"
                    assess["explanation"]="Original practice plan compared with modeled executions."
                    assess["evidence"].append(dict(id=plan["decision"]["id"],timestamp=plan["decision"]["at"]))
                    assess["limitations"]=["Simulated outcomes only; original plan preceded submitted orders.",
                                           "Recognition timestamps are not verified intrabar fill times."]
                review["execution_review"]["strengths"]=[x["rule_id"] for x in review["execution_review"]["assessments"]
                                                        if x["status"]=="CONSISTENT WITH PLAN"]
                from .trading_coach import CHECKLIST
                review["lessons"]=[dict(id=trade["trade_id"]+":"+x["rule_id"],text=CHECKLIST[x["rule_id"]],
                    evidence_ids=[e["id"] for e in x["evidence"]],interpretation=True)
                    for x in review["execution_review"]["assessments"]
                    if x["status"] in ("CONFIRMED DEVIATION","POSSIBLE DEVIATION")] or review["lessons"]
        entry=[d for d in decisions if d["decision"]["kind"]=="entry_order"]
        modes=sorted({d["exposure"] for d in entry})
        return dict(category="replay",attempt_id=aid,session_id=state["session"],
            review_cutoff_utc=cutoff,repeat_recording=state["repeat_recording"],
            entry_assistance=modes[0] if len(modes)==1 else "mixed" if modes else "no_entry_order",
            reveal_events=reveals,decisions=decisions,practice=review,
            ambiguity=deepcopy(feedback["ambiguities"]),blocked=feedback["blocked"],
            execution_model=dict(slippage_ticks=state["slippage_ticks"],max_fill_per_bar=state["cap"],
                commission_per_contract=state["commission"],fee_per_contract=state["fee"]),
            hindsight=dict(label="not known at decision",snapshots=[explain_snapshot(s,phase="hindsight")
                      for s in result["hindsight"]["snapshots"]]),
            limitations=["Model fills only. Ambiguous candidates excluded from journal metrics.",
                         "Repeat recording is not unseen practice. No actual trade comparison.",
                         "Reveal events record cursor and checkpoint order, not wall-clock exposure times."])


def practice_progress(coach, practices, *, reveal_future=False):
    """Explicitly reviewed attempts only; no implicit scan of blind attempts."""
    practices=list(practices)
    with coach.storage._mutex:
        for p in practices:
            _preflight(coach,p,reveal_future)
        require(len({p.attempt_id for p in practices})==len(practices),"duplicate attempt")
        reviews=[review_attempt(coach,p,reveal_future=True) for p in practices]
        cohorts={}
        for r in reviews:
            key=(r["entry_assistance"],r["repeat_recording"])
            cohorts.setdefault(key,[]).append(r)
        groups=[]
        for (mode,repeated), rows in sorted(cohorts.items()):
            trades=[r["practice"] for r in rows if r["practice"] is not None]
            groups.append(dict(assistance=mode,repeat_recording=repeated,attempt_count=len(rows),
                ambiguous_attempts=sum(bool(r["ambiguity"]) for r in rows),
                trends=coach._trends(trades),goals=coach._goal_progress("replay",stamp(now()),trades)))
        return dict(category="replay",attempts=reviews,groups=groups,
            limitations=["Explicit reviewed cohort only; no inference of causation or comparative trading edge."])
