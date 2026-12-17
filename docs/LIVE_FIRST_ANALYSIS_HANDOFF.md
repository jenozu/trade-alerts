# Live First v1.3 — continuous analysis handoff (draft)

## Scope and branch
Sibling of signed SNR (#24) and dashboard (#25), based on shared contracts (#23), base commit 48aea20f1919e4f5edbb9e4dcf7b30a4612f323f. Do not merge or rebase sibling drafts. No ProjectX credentials, historical research, broker execution or external feed acquisition are required for this adapter.

## Interface
Import `ContinuousAnalysis` from `src.live_first_analysis` with the repository root and src on PYTHONPATH (same conventions as the legacy application). Instantiate once per exact MNQ contract/source namespace, passing existing strategy/session configurations, explicit dataset ID, maximum completed-candle age, and explicitly classified exchange-closure gaps. `update(cumulative_completed_1m_candles, as_of_utc=..., provisional=..., connection=...)` returns a validated v1.0 snapshot. Only pass bars received by the cutoff. `replay(candles, cutoffs)` uses receipt-visible prefixes and requires `analysis_origin="engine_reconstructed"`. Cutoffs strictly increase. A changed/truncated completed prefix is rejected rather than silently rewriting history. For a correction or reconstructed timeline create a separate dataset/engine. A new ET trading date (18:00 boundary) opens a fresh session stream; rollover to another contract requires another engine.

`signed_snr={timeframe: shared_snr_reading}`, together with `snr_instrument`, accepts external PR #24-compatible data; absent values are null/unavailable. Caller must ensure receipt visibility. No signed values are computed here; legacy unsigned SNR remains solely an input to the pre-existing scoring logic. The UI may consume all six supplied readings. The adapter's LTF context is currently the latest completed 1m signed reading, not a new multiframe strategy gate.

`history` returns detached snapshots. `write_snapshot(snapshot, directory)` validates again, atomically creates a no-overwrite immutable JSON history object, then replaces latest.json. Single writer, same filesystem with hard-link support. Use separate directories for separate streams. No Telegram or order execution side effects. Caller schedules updates (e.g. every completed minute and optional provisional updates); this change does not start a daemon, connect to a provider or wire into the dashboard.

## Existing calculations and schema mapping
| Legacy owner | Shared field / treatment |
|---|---|
| data_clock, resample, validate_data, sessions | causal completed prefix, completed higher-timeframe bars, feed gates, session ET metadata |
| market_state, bias | HTF context and existing per-frame structural bias (15m/30m/1h/4h); 1m internal structure when available; unsupported 5m structure null |
| sessions | prior-day, premarket, overnight, Asia, London, week, cash-open/opening range when existing fields are present; developing extrema not mislabeled final |
| swings, liquidity, liquidity_registry | pool IDs, original creation and sweep/break/reclaim/invalidation evidence; reuse registry lifecycle |
| fvg, fvg_state, pd_arrays | computed gap bounds and lifecycle, including touch/retest/fill/inversion evidence |
| structure, structure_state, displacement | completed structural evidence and existing directional sequence flags, no automatic session bias flip |
| confluence_zones (via market_state), dealing_range | existing support/resistance zones and planner inputs |
| dol | existing primary liquidity objective; not a reversal declaration |
| trade_planner | preferred -> preferred_scenario; alternate -> alternative_scenario; unavailable slot remains null |
| live_setup_state | existing confirmation progression; scenario identity scoped to exact session and thesis; no execution implied |
| premarket_refresh | reviewed; 09:25 one-shot interface not used because continuous caller uses same causal stage calculations at each cutoff |

Existing state mappings: ARMED -> WAIT; LIQUIDITY_REACHED, LEVEL_REACHED, SWEEP_CONFIRMED, DISPLACEMENT_CONFIRMED, DISPLACEMENT_BREAK -> WATCH; MSS_CONFIRMED, ACCEPTANCE, WAIT_RETEST, RETEST_HOLDS, MICRO_BOS -> READY; ENTRY_VALID -> ENTRY VALID only when current qualifying planner thesis, exact representable risk geometry, completed checklist, fresh feed and existing entry window agree; INVALIDATED -> INVALIDATED. Missing/stale/degraded input -> NO ANALYSIS. No candidate -> WAIT on valid data. Analysis remains available outside 09:30–10:30 ET; progression uses legacy entry window; invalidation can remain visible outside it. Scenario plans are frozen on arm; absent plan retained in unoccupied prior slot as WAIT or INVALIDATED rather than silently replaced or re-ranked. Evidence is generated from completed observations, not a claim of actual fill. Aggregate state prioritizes actionable/ready/watch/wait over an invalidated other slot.

## Safety and unresolved strategy register
| Issue | Implemented boundary / unresolved decision |
|---|---|
| Target policy | Existing planner already selects structural market objectives, not fixed 25/50/75/100 increments. Expose existing exact point objectives if timeframe is identifiable. Full Live First target-zone ranking/qualification, number of targets and choice among overlapping objectives remain undecided. Do not invent them. |
| Existing target/risk filters | Preserve minimum room, mandatory TP1, structural stop constraints and existing preferred/alternate ordering. These may suppress otherwise interesting Live First hypotheses. Do not reinterpret legacy risk rules. |
| Structural zones versus point targets | Exact quarter-tick coordinates only; off-grid or unspecified source timeframe omitted, no fabricated rounded price. Multi-timeframe target provenance and new zone construction require explicit strategy decision. |
| Signed SNR | PR #24 independent; no signed signal gating/ranking policy assumed. Display input only; legacy unsigned scoring is unchanged. Multi-frame LTF aggregation not defined here. |
| Countertrend retracement / CHoCH | Existing planner families reversal/continuation only; no new retracement classification/ranking. CHoCH does not automatically reset HTF context. |
| Entry eligibility and continuity | Legacy 09:30 inclusive to 10:30 exclusive. Analysis outside that window is not permission to enter. Do not infer fills or order state. Pre-window checklist advancement and post-window qualification need strategy approval if wanted. |
| Delayed/missing data | Cumulative exact prefix and explicit receipt cutoff; unknown gaps fail closed. Exchange calendar and provider normalization are upstream responsibilities. No inferred holiday gaps. |
| Publication and restart | Immutable per-snapshot JSON plus atomic latest pointer; restart checkpoint restoration, concurrent writers, and correction revision reconciliation are not implemented. Use replay of original inputs or separate reconstruction stream. |
| Performance | Full prefix recomputation is reference implementation, not incremental cache or latency-certified live service. Integration and load testing pending. |

## Verification
`python -m pytest -q tests/test_live_first_analysis.py`
`python -m pytest -q`

Workflow: .github/workflows/verify-live-first-analysis.yml. Focused tests use normalized synthetic candles for engine output and separately hand-authored legacy observations for transition mapping. Existing contract fixture snapshot expected states are NOT strategy-engine outputs. Workflow exports validated engine-reconstructed snapshots and a manifest to the live-first-analysis-evidence artifact, along with focused/full JUnit reports, when the tests succeed. No historical profitability claims or experiments.

PR #23's 924 passing regression tests are baseline only, not verification of this branch. See the new workflow run for actual status; do not mark the draft ready until new test evidence and remaining strategy/integration decisions are reviewed.
