# Live First v1.3 — Performance Analytics handoff

## Scope and branch coordination

PR #29 remains draft at a073e8f6129ad65a2b887cbe2e44db41feb98882; PR #30
remains draft at 9320da5d41639ceb98bbce4803a180807ad1cb1e. Branch directly from
the latter; PR base feat/live-first-trading-journal. No replay dependency,
dashboard edits, provider calls, new persistence, strategy or coaching.
Reviewed master v1.3, Coach/Session Review, recorder/journal handoffs, shared
contract and RULES. Only synthetic data in tests and example.

## API

From the same already-open local journal (do not open a second recorder):

    from src.performance_analytics import PerformanceAnalytics
    a = PerformanceAnalytics(journal)
    result = a.report(category="actual", cutoff_utc="2026-12-14T16:00:00Z",
                      filters={"date_from":"2026-12-01","direction":"long"},
                      group_by="setup")
    series = a.longitudinal(category="actual", cutoff_utc="2026-12-14T16:00:00Z",
                            period="week")

Illustrative call only; use the desired real knowledge cutoff. Explicit category
actual/replay/hypothetical is required; hypothetical has no fills. Do not mix
results. report returns schema_version, category, cutoff, summary, rows, groups,
limitations. rows() returns per-trade metrics, decision references, checks,
observations, excursion and incremental realized events. longitudinal returns
periods (day, ISO Monday week, calendar month), with period cash flows, entry
cohorts, closing outcomes, execution rankings, missing information and user tags.
JSON-native output; amounts, ratios and risk are decimal strings (34 digit
arithmetic). Display clients may round. Each covered metric includes known
count and sample size; strict totals null if any component unknown, known_sum
is a partial subtotal. Empty totals zero for no events, not a missing fee.
Trade outcomes use known closed trades (both gross and net); loss is signed,
breakeven included in win rate denominator; undefined profit factor null if
no losses. Expectancy arithmetic mean, R denominator original planned risk
as in journal. No balance/account equity estimate. Curves from zero, exits
grouped at identical timestamps, maximum realized drawdown positive magnitude;
unknown net interrupts curve. Partial exit realizations are differences of
journal FIFO prefix calculations; if earlier fees unknown later net differences
also unknown even if individual later fees supplied. No claim of exact net
increments in that case. No unrealized mark-to-market.

Filter/group dimensions: trading_date, time_of_day (ET hour), day_of_week
(trading-date weekday), direction, family (recorded exact reversal/continuation
or matching-family snapshot), setup (latest visible user classification),
contract_quantity (peak open quantity), planned_risk (decimal string),
holding_seconds, confirmation_status, snr_direction (completed 1m),
snr_alignment (as published), htf_context, observation, adherence.
Observation groups overlap; null group means unknown/unobserved, not absence
of behaviour. Range filters date_from/date_to (inclusive entry trading dates),
holding_min/max (seconds), risk_min/max (USD). Six timeframe completed direction
values available on row, not recomputed; filter/group with snr_direction_1m,
snr_direction_5m, snr_direction_15m, snr_direction_30m, snr_direction_1h or
snr_direction_4h. Published alignment is not independently recalculated. No provisional direction treated as
completed. ET 18:00 rollover per shared contract; no exchange holiday adjustment.
Period financial flows by exit trading date, fee totals by fill trading date,
trade frequency/planned risk and execution discipline by entry trading date,
closed-in-period outcomes by final exit date. A cohort can close in a later
period; its outcome uses the report cutoff, not the end of that period.
No empty sessions fabricated. For historical point-in-time summaries use each
desired cutoff, not a later report filtered to past dates.

## Evidence and limitations

Journal list/history/get and decision_snapshot are cutoff-aware; same recorder
mutex ensures a coherent read. No legacy trades_at reads, no double counting.
No migration/legacy import. Journal validates MNQ identity/tick/quantity and
FIFO prices. Caller remains responsible for genuine instrument verification.
Only explicit journal decision links; digest checks and original snapshot
visibility at decision. No matching by latest snapshot or timestamp guess.
Journal v1 lacks explicit scenario choice, actual stop-order coverage and
contemporaneous exit rules. Matching exact setup family/direction is a possible
scenario comparison only. Incomplete confirmation, out-of-zone or invalidated
snapshot yields possible deviation, not proof of selected scenario or later
fill-time state. Size and original-stop opening-risk overage confirmed only
against plan recorded before entry; retrospectively recorded comparisons
possible. Size/risk compliance is not full plan adherence. Stop changes and
exit reasons reported without judgment. Early exit remains unavailable unless
future journal supplies explicit applicable exit rules. User-reported
followed_plan reported separately, not proof. No inferred FOMO/revenge/etc.
Journal vocabulary does not yet include impatience; do not invent it.
Repeated entries = additional trades sharing entry date, exact contract,
direction and explicit setup, not necessarily same structural thesis.
Best/worst executions ranked by count of confirmed deviations across both
size/risk checks, equal coverage only; ties deterministic by trade ID.
Separate net P&L rankings. Rates include denominator and known coverage.
20 known trades is an illustrative small-sample warning, not a significance
test. Trends descriptive, no causal or statistically verified improvement.

Excursions: single entry/full exit only, exact contract, explicit associated
session, all holding-window completed 1m candles visible at report cutoff.
Recorded restart or explicit producer gap overlapping holding window or missing bars -> unavailable.
Strictly interior bar extrema and fills supply lower bounds; intersecting boundary
bars supply upper bounds, including entry/exit price. Gross USD bounds
use constant quantity and multiplier. Profit giveback bounds = peak
favourable gross move minus final realized gross; no exact intrabar ordering.
This is a retrospective holding-window estimate, not decision-time evidence.
No scale-in/out excursion estimate, no post-exit horizon, no replay imports.
Candle revisions known by cutoff can revise estimates. Never enable real
retention to obtain analytics; missing bars are expected in early usage.

## Windows / synthetic verification

From repository root in PowerShell, existing Python 3.12 venv:

    python -m pip install -r requirements.txt
    python -m pytest -q tests/test_performance_analytics.py tests/test_trading_journal.py tests/test_session_storage.py tests/test_live_contracts.py
    python -m pytest -q
    python -m examples.live_first_performance_analytics

Local personal storage outside repository; no credentials or provider data
in CI. Existing upstream journal/recorder APIs unchanged. GitHub Actions
runs focused and full Ubuntu regression plus Windows focused checks.
CI evidence to be verified for the new head; no green claim based on #30.
Outstanding: actual Windows smoke test, integrated runtime regression after
coordination, explicit scenario/exit-rule provenance, scale-in/out excursion
method, complete record capture, multi-account identity, statistical trend
validation, privacy/retention permissions. No deployment or coaching.
