"""Local educational projections; no signal, order or provider access."""
from __future__ import annotations

from collections import Counter
from datetime import date
import json
from typing import Protocol
from uuid import uuid4

from .live_contracts import canonical_bytes, digest
from .performance_analytics import PerformanceAnalytics, period_key
from .session_storage import stamp, now
from .trading_journal import CATEGORIES, OBSERVATIONS
from .coach_education import explain_snapshot, confirmation_progress, educational_package, explain_with_ai

VERSION = "1.1.0"
STATUSES = {
    "consistent_with_plan": "CONSISTENT WITH PLAN",
    "confirmed_deviation": "CONFIRMED DEVIATION",
    "possible_deviation": "POSSIBLE DEVIATION",
    "unavailable": "INSUFFICIENT EVIDENCE",
}
RULES = {
    "position_size": "Original documented planned contract quantity",
    "opening_risk": "Original documented opening risk at original stop",
    "confirmation": "Associated scenario confirmation checklist",
    "entry_zone": "Associated scenario entry zone",
    "invalidation": "Associated scenario invalidation state",
    "early_exit": "Documented exit requirements, if available",
    "stop_adjustments": "Documented stop-management requirements, if available",
}
CONCEPTS = {
    "structure": "Market structure describes confirmed swing relationships.",
    "bos": "A break of structure requires the approved structural confirmation, not merely a wick.",
    "choch": "A change of character may be a retracement, not a session bias flip.",
    "sweep": "A liquidity sweep is not sufficient evidence of a reversal.",
    "displacement": "Displacement describes directional expansion through structure.",
    "fvg": "A fair value gap is a price imbalance; its presence is not an entry trigger.",
    "retest": "A retest is a return to a relevant level; a hold requires separate evidence.",
    "reversal": "A reversal requires the documented confirmation sequence.",
    "continuation": "A continuation requires the documented confirmation sequence.",
    "htf": "Higher-timeframe context and lower-timeframe momentum can disagree.",
    "snr": "Signed SNR describes directional momentum, not an independent entry or exit trigger.",
    "invalidation": "Structural invalidation is the documented condition that defeats a scenario.",
    "risk": "Entry, stop, size and targets describe the plan, not guaranteed outcomes.",
}
CHECKLIST = {
    "position_size": "Check quantity against the recorded plan before entry.",
    "opening_risk": "Check opening risk against the recorded plan.",
    "confirmation": "Review the applicable confirmation checklist before entry.",
    "entry_zone": "Review the documented entry zone before execution.",
    "invalidation": "Check whether the selected scenario remains valid.",
    "early_exit": "Record exit reasoning and applicable exit requirements.",
    "stop_adjustments": "Record stop-change reasoning and applicable management rules.",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def context(snapshot):
    if snapshot is None:
        return None
    return {k: snapshot[k] for k in (
        "snapshot_id", "session_id", "sequence", "revision", "schema_version", "as_of_utc", "analysis_at_utc",
        "instrument", "provenance", "timeframes", "htf_context", "ltf_momentum",
        "alignment", "levels", "liquidity", "fair_value_gaps", "draw_on_liquidity",
        "preferred_scenario", "alternative_scenario", "setup_state", "warnings",
        "observations")}


class PresentationAdapter(Protocol):
    def __call__(self, evidence: dict) -> dict: ...


def presentation(package, adapter=None, *, approved=False):
    """Opt-in constrained selection, not arbitrary generated factual claims.

    Adapter receives only explicitly approved evidence. It may select existing
    deterministic lesson IDs; free-form claims are not accepted.
    """
    fallback = dict(status="deterministic", lessons=package["lessons"])
    if adapter is None or approved is not True:
        return fallback
    try:
        result = adapter(json.loads(canonical_bytes(package)))
        require(type(result) is dict and set(result) == {"lesson_ids"}, "invalid output")
        ids = result["lesson_ids"]
        require(type(ids) is list and all(type(x) is str for x in ids)
                and len(ids) == len(set(ids)), "invalid selection")
        by_id = {x["id"]: x for x in package["lessons"]}
        require(all(x in by_id for x in ids), "unsupported evidence selection")
        return dict(status="validated_selection", lessons=[by_id[x] for x in ids])
    except Exception:
        return dict(fallback, status="adapter_failed")


class TradingCoach:
    def __init__(self, journal):
        self.journal = journal
        self.storage = journal.storage
        self.analytics = PerformanceAnalytics(journal)
        with self.storage._transaction():
            db = self.storage._db
            db.execute("""CREATE TABLE IF NOT EXISTS coach_reviews (
                review_id TEXT PRIMARY KEY, category TEXT NOT NULL,
                scope TEXT NOT NULL, subject TEXT NOT NULL,
                generated_at TEXT NOT NULL, payload BLOB NOT NULL, digest TEXT NOT NULL,
                parent_id TEXT REFERENCES coach_reviews(review_id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS coach_goals (
                goal_id TEXT PRIMARY KEY, category TEXT NOT NULL,
                recorded_at TEXT NOT NULL, payload BLOB NOT NULL, digest TEXT NOT NULL)""")
            for table, key in (("coach_reviews", "review_id"), ("coach_goals", "goal_id")):
                for op in ("UPDATE", "DELETE"):
                    db.execute(f"""CREATE TRIGGER IF NOT EXISTS {table}_{op.lower()}
                        BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'immutable coach record'); END""")
                db.execute(f"""CREATE TRIGGER IF NOT EXISTS {table}_replace
                    BEFORE INSERT ON {table} WHEN EXISTS(
                    SELECT 1 FROM {table} WHERE {key}=NEW.{key})
                    BEGIN SELECT RAISE(ABORT,'immutable coach record'); END""")

    def _review(self, row, cutoff):
        tid = row["trade_id"]
        t = self.journal.get(tid, cutoff_utc=cutoff)
        records = self.journal.history(tid, cutoff_utc=cutoff)
        first = t["fills"][0] if t["fills"] else None
        # Each decision is resolved at its own recorded decision timestamp by
        # TradingJournal, never by latest_snapshot_at(review cutoff).
        decisions = []
        for decision_id, link in t["decisions"].items():
            s = self.journal.decision_snapshot(tid, decision_id, cutoff_utc=cutoff)
            if s is not None:
                require(stamp(s["as_of_utc"]) <= stamp(link["decision_at"])
                        and stamp(s["analysis_at_utc"]) <= stamp(link["decision_at"])
                        and stamp(link["decision_at"]) <= cutoff,
                        "future decision evidence")
                require(s["provenance"]["analysis_origin"] != "engine_reconstructed",
                        "reconstruction cannot establish decision knowledge")
            decision_at = link.get("decision_at")
            known_plan = (t["plan"] if decision_at and t["plan"]["planned_at"]
                          and stamp(t["plan"]["planned_at"]) <= stamp(decision_at)
                          and stamp(records[0]["recorded_at"]) <= stamp(decision_at)
                          else None)
            decisions.append(dict(decision_id=decision_id, association=link,
                                  snapshot=context(s), user_viewed=None,
                                  contemporaneous_plan=known_plan,
                                  education=explain_snapshot(s, phase="decision_time")))
        # Resolve fill IDs to actual journal records (including corrections).
        ref_times = {r["record_id"]: r["recorded_at"] for r in records}
        ref_times.update({f["fill_id"]: f["executed_at"] for f in t["fills"]})
        for d in decisions:
            if d["snapshot"] is not None:
                ref_times[d["snapshot"]["snapshot_id"]] = d["snapshot"]["analysis_at_utc"]
        assessments = []
        for key, check in row["execution"]["checks"].items():
            refs = check["evidence_ids"]
            require(all(ref in ref_times for ref in refs), "unresolved assessment evidence")
            status = STATUSES[check["status"]]
            if first is None and key in ("position_size", "opening_risk", "entry_zone",
                                         "confirmation", "invalidation"):
                status = "NOT APPLICABLE"
            # Peak size and opening risk may include subsequent scale-ins.
            # These are retrospective execution comparisons, not market
            # information available at the first decision.
            assessments.append(dict(rule_id=key, rule=RULES[key], status=status,
                evidence=[dict(id=ref, timestamp=ref_times[ref]) for ref in refs],
                explanation=check["reason"],
                phase="execution_review",
                limitations=["Assessment is limited to recorded plan and executions.",
                             "Snapshot availability does not establish user awareness."]))
        observations = [dict(record_id=r["record_id"], recorded_at=r["recorded_at"],
                             tags=r["data"]["observations"], text=r["data"]["text"],
                             origin="user_supplied")
                        for r in records if r["kind"] == "note"]
        lessons = [dict(id=tid+":"+a["rule_id"], text=CHECKLIST[a["rule_id"]],
                        evidence_ids=[e["id"] for e in a["evidence"]], interpretation=True)
                   for a in assessments if a["status"] in
                   ("CONFIRMED DEVIATION", "POSSIBLE DEVIATION")]
        if not lessons:
            lessons = [dict(id=tid+":reflection", text="Review the recorded plan and explain the decision independently of P&L.",
                            evidence_ids=[records[0]["record_id"]], interpretation=True)]
        strengths = [a["rule_id"] for a in assessments if a["status"]=="CONSISTENT WITH PLAN"]
        plan_timely = row["execution"]["plan_recorded_before_entry"]
        return dict(trade_id=tid, category=t["category"], cutoff_utc=cutoff,
            decision_time=dict(decisions=decisions,
                contemporaneous_plan=next((d["contemporaneous_plan"] for d in decisions
                    if first and d["decision_id"]==first["fill_id"]), None),
                limitations=["Association is not proof the user viewed analysis.",
                             "Later journal notes are not contemporaneous market evidence."]),
            execution_review=dict(original_plan=t["plan"], plan_recorded_before_entry=plan_timely,
                fills=t["fills"], stops=t["stops"], reasoning=t["reasoning"],
                assessments=assessments, strengths=strengths, journal_records=records),
            outcome=dict(label="hindsight", metrics=row["metrics"], excursion=row["excursion"]),
            user_observations=observations, lessons=lessons,
            reflection_question="Which recorded confirmation or risk rule informed your decision?",
            limitations=["No emotions inferred from outcomes; no prediction of future results."])

    def trade_review(self, trade_id, *, category, cutoff_utc):
        cutoff = stamp(cutoff_utc)
        with self.storage._mutex:
            rows = self.analytics.rows(category=category, cutoff_utc=cutoff)
            row = next((r for r in rows if r["trade_id"] == trade_id), None)
            require(row is not None, "trade unavailable in requested category/cutoff")
            return self._review(row, cutoff)

    def period_review(self, *, category, cutoff_utc, period, key, session_ids=()):
        require(period in ("day", "week", "month"), "invalid period")
        # Validate canonical key by round trip through analytics period semantics.
        day = date.fromisoformat(key + "-01" if period=="month" else key)
        require(period_key(day.isoformat(), period)==key, "noncanonical period key")
        cutoff = stamp(cutoff_utc)
        with self.storage._mutex:
            report = self.analytics.longitudinal(category=category, cutoff_utc=cutoff, period=period)
            rows = self.analytics.rows(category=category, cutoff_utc=cutoff)
            cohort = [r for r in rows if r["dimensions"]["trading_date"]
                      and period_key(r["dimensions"]["trading_date"], period)==key]
            reviews = [self._review(r, cutoff) for r in cohort]
            summary = next((p for p in report["periods"] if p["period"]==key), None)
            # Explicit market session selection: do not imply that a market
            # recording is a personal trading or practice attempt.
            sessions = {s["session_id"]: s for s in self.storage.sessions_at(cutoff)}
            market = []
            for sid in dict.fromkeys(session_ids):
                s = sessions.get(sid)
                require(s is not None and period_key(s["trading_date"],period)==key,
                        "market session unavailable or outside period")
                require(category != "actual" or
                        (s["analysis_origin"]=="engine_recorded" and
                         s["instrument"]["data_source"]!="synthetic"),
                        "actual review requires recorded market context")
                snapshots = self.storage.snapshots_at(sid,cutoff)
                market.append(dict(session=s, snapshots=[context(x) for x in snapshots],
                    education=[explain_snapshot(x,phase="hindsight") for x in snapshots],
                    confirmation_progress=confirmation_progress(snapshots)))
            trend = self._trends(reviews)
            return dict(schema_version=VERSION, category=category, cutoff_utc=cutoff,
                period=period, key=key, analytics=summary, trades=reviews,
                market_context=dict(label="period context / hindsight, not decision evidence",
                                    sessions=market),
                trends=trend, goals=self._goal_progress(category,cutoff,reviews),
                lessons=[x for r in reviews for x in r["lessons"]],
                checklist=list(dict.fromkeys(x["text"] for r in reviews for x in r["lessons"]))[:5],
                coverage=dict(entry_cohort=len(reviews), analysis=sum(
                    any(d["snapshot"] is not None for d in r["decision_time"]["decisions"])
                    for r in reviews), user_notes=sum(bool(r["user_observations"]) for r in reviews)),
                limitations=["Entry cohorts differ from period cash flows; see analytics.",
                             "No selected market session means market context unavailable.",
                             "Counts are descriptive, not statistical significance or causation."])

    def daily_review(self, *, category, cutoff_utc, trading_date, session_ids=()):
        return self.period_review(category=category,cutoff_utc=cutoff_utc,
                                  period="day",key=trading_date,session_ids=session_ids)

    def _trends(self, reviews):
        tags = Counter()
        notes = Counter()
        checks = {k: Counter() for k in RULES}
        for r in reviews:
            seen = set()
            for n in r["user_observations"]:
                notes.update(set(n["tags"]))
                seen.update(n["tags"])
            tags.update(seen)
            for a in r["execution_review"]["assessments"]:
                checks[a["rule_id"]][a["status"]] += 1
        return dict(sample_size=len(reviews), note_coverage=sum(bool(r["user_observations"]) for r in reviews),
                    observations={k:dict(trade_count=tags[k],note_count=notes[k])
                                  for k in sorted(tags)},
                    assessments={k:dict(v) for k,v in checks.items()},
                    limitations=["Unreported behavior is unknown, not absent."])

    def define_goal(self, *, category, text, rule_id=None, observation=None):
        require(category in CATEGORIES and isinstance(text,str) and text.strip(), "invalid goal")
        require((rule_id in RULES and observation is None) or
                (observation in OBSERVATIONS and rule_id is None), "choose a tracked rule or observation")
        g = dict(goal_id="goal:"+uuid4().hex,category=category,text=text,
                 rule_id=rule_id,observation=observation,recorded_at=stamp(now()))
        with self.storage._transaction():
            self.storage._db.execute("INSERT INTO coach_goals VALUES(?,?,?,?,?)",
                (g["goal_id"],category,g["recorded_at"],canonical_bytes(g),digest(g)))
        return g

    def _goal_progress(self, category, cutoff, reviews):
        result = []
        for row in self.storage._db.execute(
                "SELECT payload,digest FROM coach_goals WHERE category=? AND recorded_at<=? ORDER BY recorded_at,goal_id",
                (category,cutoff)):
            g = json.loads(row[0])
            require(digest(g)==row[1], "goal integrity mismatch")
            # Only trades whose entry follows the goal definition.
            eligible = [r for r in reviews if r["outcome"]["metrics"]["entry_at"]
                        and stamp(r["execution_review"]["journal_records"][0]["recorded_at"]
                                  if category=="replay" else r["outcome"]["metrics"]["entry_at"])
                        >=g["recorded_at"]]
            trend = self._trends(eligible)
            result.append(dict(goal=g, sample_size=len(eligible),
                evidence=trend["assessments"][g["rule_id"]] if g["rule_id"] else
                trend["observations"].get(g["observation"],{"trade_count":0,"note_count":0}),
                note_coverage=trend["note_coverage"]))
        return result

    def save_review(self, *, category, scope, subject, cutoff_utc, parent_id=None, session_ids=()):
        """Generate internally; never persist unvalidated caller/LLM review text."""
        require(scope in ("trade","day","week","month"), "invalid review scope")
        with self.storage._mutex:
            cutoff = stamp(cutoff_utc)
            require(cutoff <= stamp(now()), "future historical knowledge cutoff")
            body = (self.trade_review(subject,category=category,cutoff_utc=cutoff)
                    if scope=="trade" else self.period_review(category=category,
                    cutoff_utc=cutoff,period=scope,key=subject,session_ids=session_ids))
            if parent_id is not None:
                p = self.get_review(parent_id,category=category)
                require(p["scope"]==scope and p["subject"]==subject and
                        p["cutoff_utc"]<=cutoff, "revision parent mismatch")
            review = dict(review_id="review:"+uuid4().hex,category=category,scope=scope,
                subject=subject,cutoff_utc=cutoff,parent_id=parent_id,
                generated_at=stamp(now()),coach_version=VERSION,body=body)
            with self.storage._transaction():
                self.storage._db.execute("INSERT INTO coach_reviews VALUES(?,?,?,?,?,?,?,?)",
                    (review["review_id"],category,scope,subject,review["generated_at"],
                     canonical_bytes(review),digest(review),parent_id))
            return review

    def get_review(self, review_id, *, category):
        with self.storage._mutex:
            row = self.storage._one("SELECT * FROM coach_reviews WHERE review_id=? AND category=?",
                                    (review_id,category))
            require(row is not None, "review unavailable")
            r = json.loads(row["payload"])
            require(digest(r)==row["digest"] and all(r[k]==row[k] for k in
                ("review_id","category","scope","subject","generated_at","parent_id")),
                "review integrity mismatch")
            return r

    def history(self, *, category, scope, subject):
        with self.storage._mutex:
            rows = self.storage._db.execute(
                "SELECT review_id FROM coach_reviews WHERE category=? AND scope=? AND subject=? ORDER BY generated_at,review_id",
                (category,scope,subject)).fetchall()
            return [self.get_review(r[0],category=category) for r in rows]

    def educational_package(self, review):
        return educational_package(review)

    def explain(self, review, adapter=None, *, approved=False):
        return explain_with_ai(educational_package(review), adapter, approved=approved)

    def replay_attempt_review(self, practice, *, reveal_future=False):
        from .coach_replay import review_attempt
        return review_attempt(self, practice, reveal_future=reveal_future)

    def save_replay_attempt_review(self, practice, *, reveal_future=False, parent_id=None):
        """Persist current explicitly revealed attempt evidence, never a caller report."""
        from .coach_replay import review_attempt
        with self.storage._mutex:
            subject=practice.attempt_id
            if parent_id is not None:
                p=self.get_review(parent_id,category="replay")
                require(p["scope"]=="practice" and p["subject"]==subject,"revision parent mismatch")
            body=review_attempt(self,practice,reveal_future=reveal_future)
            review=dict(review_id="review:"+uuid4().hex,category="replay",scope="practice",
                subject=subject,cutoff_utc=body["review_cutoff_utc"],parent_id=parent_id,
                generated_at=stamp(now()),coach_version=VERSION,body=body)
            with self.storage._transaction():
                self.storage._db.execute("INSERT INTO coach_reviews VALUES(?,?,?,?,?,?,?,?)",
                    (review["review_id"],"replay","practice",subject,review["generated_at"],
                     canonical_bytes(review),digest(review),parent_id))
            return review

    def replay_progress(self, practices, *, reveal_future=False):
        from .coach_replay import practice_progress
        return practice_progress(self, practices, reveal_future=reveal_future)

    def practice_review(self, trade_id, *, cutoff_utc):
        r = self.trade_review(trade_id,category="replay",cutoff_utc=cutoff_utc)
        return dict(practice=r, mode=None, reveal_events=None,
                    limitations=["Practice journal only; replay attempt/reveal adapter not connected.",
                                 "Simulated fills are not actual executions."])
