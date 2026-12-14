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

## Continuation checkpoint (v1.1)
Core coach still branches from merged #29–31. Replay adapter imports only on
explicit invocation. PR32 exact verified head 6b313660862ed99d1d276ccbcb70cb23a11ddc25
is overlaid into disposable CI checkouts (four source/test/example files);
no branch merge or copied replay code in PR33. Once replay is merged, use its
normal modules. See LIVE_FIRST_TRADING_COACH_TRACEABILITY.md for full audit.

    coach.replay_attempt_review(practice, reveal_future=True)
    coach.replay_progress([practice1, practice2], reveal_future=True)
    coach.explain(review) # deterministic
    coach.explain(review, adapter=mock_or_provider, approved=True)

Practice objects must belong to the same store and already be in review mode.
Explicit future reveal permanently disables new practice decisions. Never expose
this API during blind/guided play. Historical decision snapshots are sequence
bounded by PR32; wall-clock journal cutoff is separate. Reveal history uses
digest-verified read-only replay_checkpoints_v1 (pinned private seam because
PR32 has no public reveal history accessor). No arbitrary historical wall-clock
cutoff for attempts (checkpoint schema lacks recorded_at). Assumed stop-first
candidates are separate and excluded from metrics. Practice original plan is
known before simulated order submission even though the journal timestamp is
wall-clock. Quantitative plan checks use analytics values, not new financial
calculations. Practice goals use journal creation time as proxy for practice
plan creation; explicit cohort and repeated/assisted labels preserved.

Contextual education uses published evidence kinds, completed SNR and
confirmation status, never derives market events. Missing concepts explicitly
marked. Session confirmation changes are hindsight publications, including
revisions. Structured AI input is a deterministic catalog of grounded sentences,
references, phase, uncertainty and reflection prompts; provider may prioritize
and order them. Reject extra fields, unknown references or any rewritten claim
including uncertainty. Free prose not accepted because semantic verification is
not reliable. Raw user notes not sent by this interface; explicit approval is
required before invoking any provider. No external provider enabled.

Final-head validation: see PR #33 CI. No tests claimed passed until observed.

Follow-up: deterministic concept explanations now render recorded fact text
directly. The optional provider may compose sections using approved frames and
evidence references; local rendering remains authoritative. The first
continuation CI run 49373497498 found a test assumption that the first
displacement fact was a checklist record, when the fixture also includes a
recorded observation. The test now checks both distinct facts.
Use coach.save_replay_attempt_review(practice, reveal_future=True,
parent_id=...) to persist a current explicitly revealed practice report and
retrieve revisions via history(category="replay",scope="practice",subject=attempt_id).
No arbitrary historical checkpoint wall-clock cutoff is claimed.

Combined CI also overlays the unchanged integration test
tests/test_replay_analytics_combined.py from validation commit
78a1ad63a0a6de3715b66e1d2fcd7e1d3280e2e3. The adapter verifies simulated fill
provenance against the attempt's high-water mark and candle event reference,
rejecting manually injected replay ledger fills. This verifies source
association, not exchange execution or tick fidelity. Contextual AI catalog
includes replay decision and hindsight sections with distinct phases.

## Verified continuation results — 2026-12-14

Code/test/workflow checkpoint `3c0eb43c51e6cb533964e7ae40a5082c024fd6fc`, base main
`8f9b2210eae8425be099f7934ee8c035093a2cf7`. PR #33 remains draft.
[CI 49374078552](https://github.com/jenozu/trade-alerts/actions/runs/49374078552):
both regression and Windows jobs concluded **success**.

| Stage | Passed | Skipped | Failed |
|---|---:|---:|---:|
| Focused coach (Linux) | 21 | 0 | 0 |
| Storage, journal, analytics, contracts (Linux) | 107 | 0 | 0 |
| Full standalone regression | 995 | 2 | 0 |
| Combined focused coach/replay/analytics/journal/storage/contracts | 154 | 0 | 0 |
| Full combined regression | 1021 | 1 | 0 |
| Windows standalone compatibility | 71 | 0 | 0 |
| Windows combined compatibility | 97 | 0 | 0 |

Synthetic coach demonstration passed. The full suites reported 968 warnings;
the combined suite retains the optional runtime skip; the standalone suite
also skips the optional replay adapter module when replay is not installed.
These are test results, not trading outcomes. The initial failing fixture
assertion is preserved in history; no existing test was disabled.
Earlier continuation checkpoint af62d0060db1f0111cda4a3d877ae098f3f187c6
passed CI 49373782409: focused 21, dependency compatibility 107, standalone
995/2 skipped, combined focused 150, combined full 1017/1 skipped,
Windows standalone 71 and combined 93. Final checkpoint adds two coach
replay tests and two pinned cross-integration tests.

The tested checkpoint includes exact PR32 source and tests via CI-only
checkout and the additional exact cross-integration test from 78a1ad63.
No production data or provider credentials. This documentation-only follow-up
does not change runtime, test or workflow blobs. CI may run again for docs.

### Windows local combined validation (optional replay, no merge)
In a disposable clone/worktree of PR33, Python 3.12:
```powershell
git fetch origin
git switch feat/live-first-trading-coach
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt playwright
.\.venv\Scripts\python.exe -m pytest -q tests/test_trading_coach.py
git fetch origin 6b313660862ed99d1d276ccbcb70cb23a11ddc25
git checkout 6b313660862ed99d1d276ccbcb70cb23a11ddc25 -- src/blind_practice.py src/market_replay.py tests/test_market_replay.py examples/live_first_market_replay.py
git fetch origin 78a1ad63a0a6de3715b66e1d2fcd7e1d3280e2e3
git checkout 78a1ad63a0a6de3715b66e1d2fcd7e1d3280e2e3 -- tests/test_replay_analytics_combined.py
.\.venv\Scripts\python.exe -m pytest -q tests/test_trading_coach.py tests/test_coach_replay.py tests/test_market_replay.py tests/test_replay_analytics_combined.py tests/test_performance_analytics.py tests/test_trading_journal.py tests/test_session_storage.py tests/test_live_contracts.py
.\.venv\Scripts\python.exe -m pytest -q
```
Do not commit overlay files or use a working tree with unrelated changes.
Once PR32 is merged by the owner, use the integrated files normally and
revisit the pinned overlay and private checkpoint seam.

### Remaining boundaries
The provider interface validates outputs against a trusted engine-generated
review/catalog; an arbitrary in-process Python callback is not a security
sandbox. Integration must pass only trusted generated reports and invoke
only approved providers outside live analysis. No free-form provider prose.
Current practice reviews are explicitly post-practice; do not expose
unrestricted journal or saved review endpoints to blind/guided playback.
Missing strategy rules, explicit scenario selection, real execution data,
and provider retention approval remain outside this assignment. No live
latency, real-world performance or user-machine smoke test claimed.
