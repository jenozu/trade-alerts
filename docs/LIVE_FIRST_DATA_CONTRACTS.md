# MNQ Live First — Data contract v1.0.0

Status: contract regression verified on feat/live-first-data-contracts, [PR #23](https://github.com/jenozu/trade-alerts/pull/23); not merged or live-certified.
Product spec Live First v1.3 and wire schema v1.0.0 are separate versions.

## Architecture assessment

Audited trade-alerts main cd8e43158cc31d9dc1ebfcc062c64c34e558bd29 and trade-brain main
5144e84397756e56b7293ab0cb454ef09edaf6df on 2026-12-11. PR #22 is open/draft
at 98b86e77164b22817eee91fe1a4fcb344ad21755, documentation only; its Live First roadmap
and historical instrument audit govern the proposed direction. Other open PRs #10–13,
#20–21 are research specification/queue work. No branch was merged or rewritten.
Sources: trade-brain 20-Architecture/LIVE_FIRST_SPEC.md, Trading Coach and Session Review.md,
70-Project-State/Live First Agent Handoff.md, 30-Decisions/MNQ Primary Instrument.md,
Local First Deployment.md; trade-alerts RULES.md, REPOSITORY_STATE.md, phases.md,
docs/LIVE_EXECUTION_ASSISTANT_ROADMAP.md and PR #22.

| Existing implementation | Retained role / new boundary |
| --- | --- |
| src/market_state.py | Legacy 1.0.0 dictionary, status, as_of, atomic files and causal sections; do not overwrite or reinterpret as new schema. |
| src/data_clock.py, src/resample.py, src/sessions.py, src/validate_data.py | Existing availability, candle-completion, sessions and validation rules; remain strategy authority. |
| src/projectx_client.py, src/rollover.py, config/projectx.yaml.example | Existing REST/contract normalization, history, freshness and segment isolation; integration owner maps verified data, no new connectivity here. MNQ already default. |
| src/snr.py, config/strategy.yaml | Legacy unsigned research quality/efficiency and completed merges; keep separate. Signed engine pending. |
| src/structure.py, src/liquidity_registry.py, src/fvg.py, src/confluence_zones.py, src/dol.py | Existing structural features; new layer serializes evidence, does not detect it. |
| src/trade_planner.py, src/live_setup_state.py, src/premarket_refresh.py | Existing legacy planner and causal one-transition core; no new qualification or signal rules. Adapter pending; legacy intermediate states must be explicitly mapped. |
| src/telegram_transport.py, src/production_logging.py | Existing transport/logging; future adapter consumes validated state/events. |
| tests/test_market_state.py, test_live_setup_state.py, test_snr.py, test_pipeline_contract_isolation.py, test_phase3_serialization.py | Existing regression coverage retained. Historical 824 pass result is not a fresh baseline. |

No new validation/storage dependency. Python 3.11+ stdlib JSON, Decimal, zoneinfo,
hashlib; Windows already uses tzdata in requirements.txt. JSON Schema draft 2020-12
is a language-neutral shape reference; Python semantic validation is mandatory.
No runtime service, database, extension change or strategy engine change.

## Wire conventions

- contract_type = mnq-live, schema_version = 1.0.0. Both required on snapshot
  and recording event. Nested records inherit that version; standalone candle
  JSONL is interpreted using the versioned fixture manifest. In a future stream
  negotiate the same version in the transport handshake; not yet implemented.
- JSON Schema: schemas/live_first/v1.schema.json ($defs for individual models).
  Reject missing required keys, unknown keys, invalid enums, NaN/Infinity and
  malformed timestamps. Nullable fields are required keys with null where
  unknown, not absent. Empty arrays mean evaluated and no entries, except
  observations/drawings/warnings which may be empty when none published.
  Zero is a valid numeric observation. No probability field.
- All *_utc strings are timezone-aware ISO 8601 UTC (+00:00 or Z). Canonical
  examples use +00:00. Candle open/close are interval bounds [open, close).
  available_at = source or feature first knowable time, received_at = local
  receipt, as_of = observation knowledge cutoff, analysis_at = publication
  time. A receipt later than cutoff is rejected. A completed bar cannot
  be available before close; a provisional bar must be available before close.
- ET context is America/New_York including DST offset. trading_date uses
  existing 18:00 ET rollover convention (simple date calculation; exchange
  holiday/calendar ownership remains sessions/feed). Phase is producer-labelled;
  no change to config/sessions.yaml, including RTH open availability at 09:31.
- Price is JSON number in points. Executable values and fixture levels must
  be on 0.25 tick grid. Use Decimal(str(value)) for exact tick and monetary
  calculations. Do not silently round source data; adapter must choose reviewed
  execution rounding separately. All financial values are USD.

## Field reference

All fields required unless marked optional. See $defs and inline examples for
types. Python validators accept dicts and return detached JSON copies. They do
not persist, send, or mutate state. ContractError (ValueError) indicates rejection.

### Instrument, candles and feed

Instrument: symbol MNQ; contract_id exact provider ID or SYNTH:MNQ:*; contract_name
quarterly name; tick_size 0.25; tick_value 0.50; point_multiplier 2; currency USD;
rollover_id stable segment identity; data_source synthetic/projectx_history/
projectx_live/recorded/reconstructed; metadata_verified boolean. Synthetic
metadata never verified. ProjectX identity namespace is shared across history
and live for one exact contract, but each candle preserves data_source.
Other source namespaces are separate. Prefer preserving original provider
source for recorded/reconstructed analysis, and express analysis mode in
provenance. A source change never permits cross-contract mixing. Provider
metadata must be verified locally; ID prefix is a guard, not proof.
Source and metadata validation is not provider authentication.

Candle: instrument, timeframe (1m/5m/15m/30m/1h/4h), open_utc, close_utc,
available_at_utc, received_at_utc, completed boolean, open/high/low/close,
volume integer or null. Duration and OHLC enclosure validated. Strict
normalized candle series rejects duplicate/overlap/order errors; reports
gaps as UTC boundary tuples, not inferred missing trades. Calendar closure
classification, deduplication/reconciliation and resampling remain feed/engine
tasks. No daily/2m/3m candle wire model in this version; legacy modules retain them.

Feed: connection connected/disconnected/reconnecting/unknown; freshness
fresh/stale/degraded/unknown; last_received_utc or null; age_seconds as_of minus
receipt; completed_age_seconds as_of minus last completed candle close (null
if absent); max_completed_age_seconds configured bound or null; reason nullable;
warnings list of strings. No hardcoded production stale threshold: feed owner
supplies configured limit, sets quality status, and handles missing bars.
ENTRY VALID requires fresh connection, completed base bar, configured bound,
and verified instrument (synthetic manual examples excepted). This is a second
line of defense, not a complete feed-health classifier. Fixture bound 90s is
illustrative only. Provisional bars do not qualify completed confirmations.

### Analysis, SNR and structure

timeframes object always contains 1m,5m,15m,30m,1h,4h. Each entry contains
nullable structure evidence and signed SNR object; htf_context, ltf_momentum,
alignment independently nullable strings. Evidence object: id, kind,
description, observed_at_utc, available_at_utc, completed boolean. Observations
array contains evidence used by scenario/checklist; IDs unique in snapshot.
A completed confirmation must reference an existing completed evidence object.
No inferred fills from evidence or target touches.

SNR: timeframe, value (signed), direction bullish/bearish/neutral, slope,
change (numeric or null), history (ordered completed samples of candle_utc,
available_at_utc,value), candle_utc (bar open), available_at_utc, completed,
availability available/warmup/missing/zero_atr/unavailable, calculation_version
signed-close14-wilder-atr14-v1. For unavailable readings all current numeric,
direction, time and completed fields null. Prior history may remain if causal.
Direction strictly >1.25 bullish, <-1.25 bearish, inclusive neutral otherwise.
Target reference is (close[t]-close[t-14])/ATR(14), Wilder smoothing.
No ATR or SNR calculation implemented; parity and exact warmup, slope window,
and production aggregation boundaries belong to the signed SNR task.
Fixture slope is illustrative change per bar, not a new strategy definition.

Levels, liquidity, fair_value_gaps, support_resistance: nullable arrays of
level records; draw_on_liquidity nullable level record. Level fields id, kind,
label, timeframe (including 1d or session), zone {lower,upper}, source, status,
available_at_utc. Equal bounds for a line; status can identify developing,
final, active, mitigated, swept or invalidated, as supplied by engine.
No causal strategy inference from kind/status. Structure per timeframe is an
evidence summary; richer event sets go in observations. Liquidity target and
reversal confirmation remain distinct. Legacy HTF/CHoCH behavior untouched.

### Scenarios

preferred_scenario and alternative_scenario nullable, independently ranked.
Scenario: id (stable thesis identity), direction long/short, family string,
preference preferred/alternative, state, evidence_ids, htf_context, ltf_momentum,
confirmations (each id, description, status outstanding/completed, evidence_id
null or completed evidence reference), entry_zone nullable lower/upper,
stop_loss nullable price, targets array of 0–4 structural level records,
invalidation_conditions list of strings, risk_distance_points nullable,
risk_warnings list. Checklist includes required confirmations; filter by status
for completed/outstanding. Stop must lie outside entry zone when both present.
Risk distance = conservative far edge of entry zone to stop (not a mandated
monetary limit). Targets must be on the forward side of entry zone; order
and ranking remain planner authority, no fixed target spacing. A valid entry
requires nonempty completed checklist, entry/stop and invalidation criteria.
No forced scenario if context is unavailable. No mandatory targets.
Setup states exactly WAIT, WATCH, READY, ENTRY VALID, INVALIDATED, NO ANALYSIS.
ENTRY VALID is cross-checked against a matching scenario and safety gate;
stale/degraded/unknown feed rejects WATCH/READY/ENTRY VALID for both aggregate
and scenario states. Other state transitions are the engine owner's responsibility. Momentum
weakening and target reached are observations, not setup states.
Legacy ENTRY_VALID must map explicitly to wire ENTRY VALID; no automatic
mapping of other intermediate states yet. ENTRY VALID is not execution.

### Drawings and snapshot identity

Drawing: id, type horizontal_line/zone, label, zone bounds (equal for line),
timeframe, nullable scenario_id, source, status active/stale/invalidated/reached,
available_at_utc. Derive id using stable_drawing_id(instrument,session_id,
level_id,drawing_type), not changing price or snapshot sequence. Drawing IDs
unique within snapshot; scenario refs must resolve. Topstep export helper
returns only active horizontal lines when chart contract matches and feed
fresh; synthetic export requires explicit allow_synthetic=True for testing.
No browser integration or automatic transmission. Separate dashboard may
render zones; no zone-to-line conversion without a separate approved design.

Snapshot: contract_type/schema_version, snapshot_id (unique), session_id,
sequence (monotonically increasing integer, starts >=1), revision (0 initial),
supersedes_id nullable, as_of_utc, analysis_at_utc, session_et
{timezone,timestamp,trading_date,phase}, instrument, feed, last_completed_candle,
provisional_candle, timeframes, htf_context, ltf_momentum, alignment, levels,
liquidity, fair_value_gaps, support_resistance, draw_on_liquidity, preferred_scenario,
alternative_scenario, setup_state, drawings, warnings, observations, provenance.
Provenance has analysis_origin manual_example/engine_recorded/engine_reconstructed,
strategy_version, config_version, dataset_id. Manual examples require synthetic
instrument. Engine version should be exact code SHA and config digest when
producer can supply them; fixtures say not_executed.

### Recording, journal, coach and replay

Recording event: contract_type/schema_version, event_id, session_id, sequence,
kind, occurred_at_utc, available_at_utc, instrument, origin, nullable snapshot_id,
related_event_id, trade_id, details. Origin synthetic/recorded/reconstructed/
practice/manual_actual. Kinds and details:
- candle: {candle}; feed/observation/journal_note: {message};
- snapshot/revision: {snapshot_digest}; referenced snapshot must be retained
  separately by recorder. Digest = SHA-256 of canonical_bytes(snapshot).
- rollover: {next_instrument}, requires different same-source contract; start
  new stream. restart: {last_snapshot_id,last_snapshot_sequence}.
- practice_trade/manual_fill: {side buy/sell,quantity integer,price,fees_usd
  nullable,reason nullable}; optional fill_id,plan_snapshot_id,execution_cost_source.
  Separate fill events permit scale-in/out. Actual manual fills cannot use
  synthetic identity. No execution is inferred. Stop changes and journal
  reasons can be recorded as linked notes; structured stop-change and
  CSV-specific reconciliation schema are later journal tasks.
- coach_review: {message,evidence_snapshot_ids,evidence_event_ids}; must refer
  to decision-time facts, not infer personal intent. Recorder/coach owns
  resolving snapshot links and enforcing evidence visibility.

Sequence validator: one session and one contract namespace, unique IDs,
increasing sequence and nondecreasing publication/availability timestamps.
Event occurred_at may be out of order if late receipt is explicitly recorded.
Related event and coach evidence_event_ids must precede current event. Persist immutable snapshot/event bytes,
not mutable latest pointers; latest may be a separate atomic projection.
Revision appends a new ID, same as_of, revision+1, supersedes prior known
version; no forks. This first contract supports revisions only at latest
knowledge cutoff (monotonic as_of). Late data with a newer receive time
requires a new cutoff; historical recomputation uses separate reconstructed
stream. Never silently overwrite original recorded analysis. Cross-session
index, persistent sequence allocation, crash atomicity, storage, retention,
deduplication and resolving snapshot IDs/digests are recorder responsibilities.
snapshots_visible_at(stream,cursor_utc) filters by publication time, so later
revisions remain hidden before publication. Blind replay additionally hides
future bars, outcomes and original analysis until explicit reveal; no replay
UI/engine implemented.

Risk helper risk_amount(instrument,points,quantity,execution_cost_usd=None)
returns gross_usd and total_usd as exact decimal strings. Unknown cost means
total null, not zero. Costs are supplied total estimate, not inferred fees.
Actual P&L/R/MFE/MAE require actual fills, quantities, costs, holding window and
verified metadata, and are not calculated by this assignment.

## Examples and use

From repository root (Windows PowerShell, existing venv):
    python -m pytest -q tests/test_live_contracts.py
    python -m pytest -q
    python -m tests.fixtures.live_first.generate .\synthetic-output

Use a private scratch directory, never data/raw/projectx or archives. The
generator writes manifest.json, per-case 1m/5m/15m/30m/1h/4h JSONL plus
snapshots.json, integrity_cases.json and recording_events.json. It produces
12 calendar days of minute history with simplified session breaks and
UTC-anchored complete higher-timeframe buckets, enough for indicator warmup
but not production-calendar or provider parity. No random seed needed.
All behavior examples are manually authored expected state, not strategy
engine output. Price paths, target levels and illustrative SNR are designed
to exercise UI fields; not golden strategy labels. Raw integrity inputs
are intentionally malformed and must not be passed as normalized data.

Committed examples: tests/fixtures/live_first/no_analysis.json (null unknowns);
ready.json (zero volume/SNR, completed and pending confirmation, line).
Generator includes all 15 behavior cases, opening 07:00, 09:00, 09:25, 09:28,
09:29, 09:30, 09:37 ET, feed failures, reorder/duplicate/gap/rollover/mismatch,
provisional/READY, warmup/missing, revision/restart and recording associations.

    import json
    from pathlib import Path
    from src.live_contracts import validate_snapshot, topstep_lines, risk_amount
    from tests.fixtures.live_first.generate import history, session_snapshots
    state = validate_snapshot(json.loads(Path("tests/fixtures/live_first/ready.json").read_text()))
    lines = topstep_lines(state, state["instrument"]["contract_id"], allow_synthetic=True)
    bars = history("bullish_reversal")
    snapshots = session_snapshots("bullish_reversal", bars)
    print(risk_amount(state["instrument"], 20, 4))  # gross 160, total unknown

A separate adapter must map legacy output to new contract; do not relabel
legacy market_state schema_version 1.0.0 as mnq-live. Legacy exports unchanged.
Consumers check both type and version. For a real live consumer, call
validate_snapshot(state, expected_namespace="projectx", expected_analysis_origin="engine_recorded").
Use expected_namespace="synthetic" in fixtures; do not route synthetic snapshots
to real alerts or recordings. Breaking changes require major version,
additive changes require reviewed minor version and explicit validator support.
Strict unknown-field rejection means no silent minor-version downgrade.
On ContractError: reject payload, preserve last good immutable record but mark
it stale in presentation, show error reason, suppress actionable alert/export.
Never substitute null with zero or silently use yesterday's plan.

## Component ownership and outstanding decisions

ProjectX owner: exact active MNQ contract/provider metadata, verify entitlement,
receive timestamps, completed/provisional bars, gap reconciliation, staleness,
rollover and backfill. Use validate_instrument, validate_candle, validate_candle_series.
No credentials/order/account endpoints here.

Signed SNR owner: new separate module, six timeframe signed values and history,
verified Pine parity on identical candles including Wilder seed/indexing,
zero ATR and missing bars. Use validate_snr and snr_direction; no changes
to legacy src/snr.py. Avoid using SNR alone for entries.

Dashboard: consume validate_snapshot, feed and nullable fields; use committed
JSON or generated synthetic snapshots. Draw exact zones/lines, stable IDs,
no automatic execution; no need for live data or extension. Chart scope remains
local line import only. Telegram deduplication belongs transport/state adapter.

Recorder/replay: validate_snapshot_sequence and validate_event_sequence;
append canonical bytes, use as-of and publication timestamps, stable session
IDs; retain original vs reconstructed, never use latest projection for blind
replay. Storage selection, retention/permissions, gap policies and atomic
recovery remain open. Windows local-first loopback, no VPS.

Journal/coach/analytics: use manual_fill vs practice_trade origins, trade_id,
snapshot/event refs and cost-aware instrument metadata. Preserve decision-time
facts and uncertainty, explicit unknown fees, no account data in GitHub,
no automated execution. Actual trade CSV schema, fill reconciliation, review
horizon, MFE/MAE and stop-change model pending.

Strategy decisions deliberately not made: exact HTF hierarchy, BOS/MSS/CHoCH,
sweep and retest rules, transition mapping, zone ranking/offsets, structural
stop buffer, target selection, entry/refresh window, rollover policy, session
calendar and indicator aggregation parity. Do not change historical research.
Review engineering choices: strict schema, conservative worst-edge risk,
source namespace, publication-ordered latest-cutoff revisions, fixture calendar,
completed-bar freshness threshold contract. No phase declared complete.

## Verification status

Code checkpoint tested: 72c903061e7937a41c3ca7dc8104f7cc0b0f29b8.
[Successful GitHub Actions run](https://github.com/jenozu/trade-alerts/actions/runs/48932808503),
job 150498948151, Python 3.12 Ubuntu hosted runner, 2026-12-12 UTC
(2026-12-11 ET). A test-only workflow
.github/workflows/verify-live-contracts.yml was added to overcome the local
checkout restriction, using the repository's existing test setup conventions.
No experiments, secrets, external live data, deployment or order actions.

- Focused `python -m pytest -q tests/test_live_contracts.py`: **57 passed in 11.84s**.
- Full `python -m pytest -q`: **924 passed, 968 warnings in 38.52s**.
- Earlier checkpoint f194e2c27f9d9760296bd8162fdfe77b3ac25f35:
  53 focused passed, 920 full passed; superseded by above.
- Synthetic coverage: all 15 behavior cases and 7 checkpoints/case validated,
  adverse input cases checked, and one-case six-timeframe export/readback,
  manifest, recording and integrity JSON validated. Full 15-case file export
  was not independently executed; the cases themselves were exercised.
- Warnings: NumPy timedelta deprecation, pandas incompatible datetime dtype
  FutureWarning and DataFrame fragmentation PerformanceWarning in existing
  code/tests. No new live_contracts.py/test_live_contracts.py warning sites
  identified. Existing warning remediation is separate; no warning suppression.
- Repository read through GitHub connector; local clone failed DNS resolution.
  A fresh pre-change baseline could not be executed, and Windows-specific
  environment/smoke tests remain pending. Full post-change suite passed on CI.
- No live/provider/Pine/strategy-output parity validation, no historical
  experiment reruns, no archival changes. Manual state examples are not
  golden strategy outputs. Full roadmap phases remain incomplete.
- Documentation-only status commit follows the tested code checkpoint; the
  runtime source, schema, fixtures, tests and workflow are unchanged.

PR #23 is a draft for user review. Do not merge automatically.
