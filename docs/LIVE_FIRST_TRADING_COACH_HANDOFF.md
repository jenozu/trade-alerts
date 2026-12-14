# Trading Coach — initial draft implementation

Parent main 8f9b2210eae8425be099f7934ee8c035093a2cf7, merged #29–31.
#32 is optional and not imported. No strategy, signal, provider, dashboard,
or execution changes. Synthetic data only.

## Backend interface (Windows Python 3.12)

Use the same application-owned SessionStorage and TradingJournal instances.
Construct TradingCoach(journal). Call trade_review(trade_id, category="actual",
cutoff_utc=...), daily_review(category="actual", trading_date="2026-12-10",
cutoff_utc=..., session_ids=...), or period_review(category=..., period="week"
or "month", key=ISO Monday or YYYY-MM, cutoff_utc=...). Use explicit UTC cutoff
and only selected session IDs. These are local Python interfaces, not HTTP.

define_goal(category=..., text=..., rule_id="position_size") or specify an
existing journal observation tag instead. Goals count only entries after
definition. save_review(category=..., scope="trade"/"day"/"week"/"month",
subject=trade ID or canonical period key, cutoff_utc=..., parent_id=optional)
persists an immutable revision in the same SQLite database; history and
get_review read that history. No separate ledger. Use the caller-owned storage
lifetime and run review computation outside the live event loop.

Financial metrics and plan comparisons come from PerformanceAnalytics.
Decision snapshots use journal's digest-verified association at the decision
time, not the latest snapshot. Context selected for a period is hindsight
only. Recorded notes are explicit observations, not inferred emotions.
No aggregate discipline score or invented confirmation rules. Peak size and
opening risk are execution comparisons, not first-decision market evidence.
Unknown evidence stays unknown. User awareness is never assumed.

Optional presentation(package, adapter, approved=True) accepts only IDs of
existing deterministic lessons; it rejects arbitrary text and unknown IDs.
No provider configured. Do not invoke with private information without
explicit approval. Default output is deterministic. Adapter failures fall back.
Concept glossary is static (CONCEPTS); not evidence that an event happened.

practice_review is a replay-category journal projection only. PR #32 attempt
mode, reveal events, ambiguous fills, and practice-vs-live comparison require
a separate adapter after integration. No claim that simulation is actual.
No independent confirmed late-entry or stop/exit violations when rules lack
evidence. No automatic detection of all behavioral patterns. Session market
context requires explicit selection. No production-data, performance or
live-latency validation. Review schema version 1.0.0; source snapshot versions
are retained in provenance. Review payload contains private data and must not
be uploaded. No external AI is enabled.

## Validation

From repository root in a local venv:
python -m pip install -r requirements.txt
python -m pytest -q tests/test_trading_coach.py
python -m pytest -q tests/test_performance_analytics.py tests/test_trading_journal.py tests/test_session_storage.py
python -m pytest -q

GitHub Actions focused and full regression plus Windows compatibility are
required before claiming completion. This draft is not acceptance-certified.

Synthetic demo: python -m examples.live_first_trading_coach
The decision-time plan is shown only if recorded by the linked decision timestamp; a plan known by fill time is not necessarily known earlier.
