# File coverage — Batch 1 partial
All application entries below refer to jenozu/trade-alerts @ 027108f2ab62acfc59a7cb6c97bf6b51968882ec (PR34 head), not main or a merge commit. Static inspection scopes below; independent execution evidence separately recorded in TEST_EVIDENCE.md and later coverage entries.
| Path | Symbols / locations reviewed | Requirements | Associated tests inspected | Result / findings | Outstanding |
|---|---|---|---|---|---|
|src/signed_snr.py|_next_atr, _tr, calculate_signed_snr, _alignment, build_multitimeframe_signed_snr (29–180)|SNR-1–4|tests/test_signed_snr.py|Static formula/seed/strict sign, cutoff and preview separation supported; no aggregation inside module|Independent CI and original Pine export parity; production aggregate boundaries|
|src/live_first_analysis.py|_frame, legacy_features, _level, ContinuousAnalysis.__init__, update, _adapt, _adapt_scenarios, replay, write_snapshot (68–613)|STR-1–7, DATA-1, PROV-1|tests/test_live_first_analysis.py|Partial: safety gates and directional separation visible; F-001, F-002, F-003; S-001|Real synthetic path coverage; underlying feature causality; runtime backfill path|
|src/live_setup_state.py|scenario_id, arm_scenario, _validate_update, _trigger_reached, _invalidated, _next_state, advance_scenario (48–259)|STR-2–5|test_live_first_analysis manual transition test; tests/test_live_setup_state.py not inspected|Partial: explicit states, one transition/update; S-001, S-002|Inspect original state tests; source flags and event associations|
|src/trade_planner.py|_settings (77–105), _attempt_candidate (392–617)|STR-4, STR-6|tests/test_trade_planner.py not inspected|Partial: structural stop, objective ordering, legacy mandatory gates F-002|Remaining helpers, config, planner tests; strategy owner decision|
|src/live_contracts.py|validate_candle, validate_candle_series, snr_direction, validate_snr, validate_feed, validate_scenario, validate_snapshot (148–448)|CON-1–3, SNR-2, STR-4|tests/test_live_first_analysis, tests/test_signed_snr; contract tests not yet inspected|Partial: duration, source, receipt, stale-entry and directional price checks; S-003|Schema equivalence, sequence, events, risk/export helpers, full test suite|
|tests/test_signed_snr.py|all tests (1–174)|SNR-1–4|self|Inspected assertions: constant range, variable ATR, boundaries, gaps, prefix, preview, alignment|Execution and external oracle|
|tests/test_live_first_analysis.py|all tests (1–170)|STR-1–7, DATA-1|self|Manual flag transition tests explicitly not candle-derived; real candle test asserts premarket/freshness, not entry validity|Independent causal paths|
|tests/fixtures/live_first/generate.py|instrument, candle, history, aggregate_complete (1–115 excerpt)|SNR-4, CON-1|above|Fixture ticks divided by 4; aggregation explicitly fixture-only|Remaining generator and production aggregator|
|docs/signed_snr_reference.pine|formula and ta.atr (1–15)|SNR-1|none|Reference script only, not TradingView output|Original export and matching input candles|
|.github/workflows/verify-signed-snr.yml|checkout, install and pytest steps|TEST-1|none|Existing developer workflow inspected; no independent run inferred|Logs and exact revision|
Specification: jenozu/trade-brain @ 5144e84397756e56b7293ab0cb454ef09edaf6df, 20-Architecture/LIVE_FIRST_SPEC.md §§3–7, 10 inspected; remaining original strategy sources pending. Shared docs at application main 8f9b2210eae8425be099f7934ee8c035093a2cf7 inspected previous checkpoint. No full-file audit assertion for partial excerpts.

## Second inspection (same pinned PR34 027108f2ab62acfc59a7cb6c97bf6b51968882ec; trade-alerts unless indicated)
| Path | Symbols / lines inspected | Requirements | Associated tests | Result | Remaining |
|---|---|---|---|---|---|
|src/live_first_runtime.py|bucket, aggregate, Publication, Orchestrator.consume/_new_engine (30–212)|DATA-1–3, SNR-4, STR-7|test_live_first_runtime.py:127–147 inspected|UTC exact full buckets, max receipt; prefix change fails before replacement F-001; epoch resets records, provider recording disabled|Full runtime integration, latency, restart and other tests|
|src/live_projectx.py|price,size,active_instrument,ReadOnlyREST, MarketHub._handle/subscribe/poll, CandleStore ingest/reconcile/health, ConnectionManager (49–136,196–574)|DATA-1–4, SEC-1|test_live_projectx.py:1–104 inspected; recovery tests listed only|F-001 expanded, F-005/F-006/F-007; fail-closed metadata and feed freshness|Full REST transport, hub handshake, local calendar app and full tests|
|src/resample.py|validate_input_dataframe,_metadata_aggregation,_session_aware_daily,resample_timeframe,generate_standard_timeframes (48–227)|SNR-4, STR-7|test_resample_daily_session.py, test_resample_short_timeframes.py, test_resample_timeframe_visibility.py not inspected|Static ET daily, UTC intraday in caller, completed count; standalone duplicate guard absent, normalized live caller protects|DST and holiday tests, independent full buckets|
|src/data_clock.py|normalize_as_of,visibility_times,filter_as_of,summarize_as_of,filter_resampled_results_as_of (50–263)|STR-7|test_data_clock.py not inspected|Static aware UTC + completion/availability filter; uses nominal not receipt clock in legacy caller|Dependency causality, suffix tests|
|src/swings.py|_pivot_flags,_add_scope first half (38–158)|STR-7, STR-2|test_swings.py not inspected|Pivot emitted only at right confirmation; rest unverified|Active/equal/swept lifecycle|
|src/structure.py|add_atr_if_missing,add_body_statistics,add_displacement,detect_structure_breaks,deduplicate_breaks,classify_structure_events,_ordered_core_sequence,add_core_sequence_flags,_ordered_fvg_confirmation,add_fvg_structure_sequences,_ordered_continuation_confirmation,add_production_setup_sequences,enrich_structure_features (141–223,267–382,431–781,824–883)|STR-2–5, STR-7|test_structure.py:23–138 inspected; remaining tests names only|Close vs wick guard, ordered core; F-004; dependencies pending|Full candle-generated structure state, swings, FVG identity, expiry|
|src/liquidity.py|_candidate_levels,enrich_liquidity_features (43–164)|STR-2, STR-7|tests/test_liquidity.py not inspected|Penetration/reclaim and rolling recent flags, source/value dedup; S-001 remains|Registry lifecycle and exact trigger binding|
|src/fvg.py|build_fvg_settings,detect_fvg_creation,track_fvg_lifecycle,attach_fvg_events_to_bars,enrich_fvg_features (123–228,303–477,583–619)|STR-2–5,STR-7|tests/test_fvg.py not inspected|Three-candle bounds, subsequent hold/inverse, directional aggregate events lose object identity; S-001|Nearest active logic, multi-TF fvg_state; ambiguity after full fill|
|src/bias.py|calculate_timeframe_bias,_merge_completed_bias_features (141–346)|STR-1,STR-7|tests/test_bias.py not inspected|Right-side pivot delay, neutral until close break, backward merge by LTF open (conservative one-bar lag)|Hierarchy/weights and dependency tests|
|src/scorer.py|data_is_healthy,entry_window_valid,thesis_valid,stale_setup,failed_retest,score_setup (296–601)|STR-1,STR-4|tests/test_scorer.py not inspected|Clamped confluence score not probability, legacy SNR score and hard disables; upstream columns and harmonization pending|Full scorer dependencies|
|src/trade_planner.py|_confirmation_criteria (327–391), previous sections|STR-2–6|existing planner tests not inspected|F-004 micro-BOS substitution; comparison document|Remaining functions, true end-to-end|
|config/strategy.yaml|market/HTF, FVG, displacement, structure, scoring, stop/target settings (1–48,212–237,316–410,441–463)|STR-1–6|not executed|Legacy defaults documented, approval decisions separated|All config/strategy notes|
|trade-brain 5144e84397756e56b7293ab0cb454ef09edaf6df: 10-Strategy/Market Structure.md, Premarket Breakout.md, Risk Management.md|full text each|STR-1–7|N/A|Historical baseline vs v1.3 distinguished|Other decisions/source provenance|
|tests/test_live_projectx.py|fixtures, single quote/trade, REST authority/gap tests (1–104)|DATA-1–4|self|Full quote and single trade shape only in reviewed excerpt; existing test explicitly expects gap insertion rejection|Remaining recovery tests|
|tests/test_live_first_runtime.py|aggregation and calendar tests (127–147)|SNR-4, DATA-1–3|self|Tests max receipt and unapproved gap; no independent result inferred|Remaining tests|
|tests/test_structure.py|fixture settings, close/wick, BOS/MSS tests (23–138)|STR-2–5|self|Manually injected levels/flags; not end-to-end candle evidence|Remaining assertions|

### Additional inspected functions at 027108f2ab62acfc59a7cb6c97bf6b51968882ec
| Path | Symbols and lines | Requirement | Tests | Result | Remaining |
|---|---|---|---|---|---|
|src/swings.py|_add_scope remainder, _add_equal_clusters, _add_swept_state, _premium_discount,enrich_swings (158–517)|STR-2, STR-7|test_swings.py not read|Forward loops, causal confirmation index, no retroactive clusters in reviewed path|Independent confirmed-pivot test|
|src/structure.py|add_internal_structure_trend (224–266)|STR-1, STR-7|component chain provides explicit context; production trend not executed independently|HH/HL, LH/LL, unknown until adequate pivots|Full pipeline|
|src/structure_state.py|enrich_structure_state (94–567)|STR-3–5|tests/test_structure_state.py not read|Uses close break + strong directional displacement score, tracks reclaim, failed break only when no strong displacement. No micro BOS requirement in sequence downstream.|Actual production displacement scores, linked event identity|
|src/market_state.py|build_market_state (309–399,440–554)|STR-1–7|tests/test_market_state.py not read|Filters completed rows, projects generic last-row flags; no candidate-specific association in this projection|Remaining source, full integration|
|src/liquidity_registry.py|_known_at,_session_key,_pool_id,_static_candidates,partial _swing_candidates,build_liquidity_registry (111–171,241–345,476–806)|STR-2,STR-7|test_liquidity_registry.py not read|Stable pool identity, chronological creation and forward sweep/reclaim; same-bar interpretation and active replacement pending|Importance/equal candidate remainder, full tests|
|src/fvg.py|add_nearest_active_fvg (478–564)|STR-7|component perturbation executed, nearest fields not asserted|Creation/invalidation masked by timestamp; assumes completed input|Nearest fields suffix test|
|src/fvg_state.py|_prepare,_atr,build_fvg_objects partial,build_multitimeframe_fvg_objects,materialize_fvg_state_as_of,nearest_fvg_snapshot (55–143,539–661,797–1113)|STR-7, replay visibility|test_fvg_state.py not read|S-004 raw columns; nearest helper selects causal fields|Lifecycle fast implementation and consumers|
|src/bias.py|_bias_layer_settings,combine_weighted_bias,combine_hierarchical_bias,combine_htf_bias,enrich_htf_bias (347–676)|STR-1|test_bias.py not read|Explicit intraday/macro hierarchy and conflicts; unknown count available|Independent weighting test|
|src/trade_planner.py|_trigger_zone,_dol_target,_objective_specs,_objectives,_target_record,build_trade_plan (146–326,742–798)|STR-4,STR-6|test_trade_planner.py not read|Nearest/structural targets, preferred by quality/score, F-002; midpoints not zones|Execution-only path separate, tests|
|jenozu/trading a660e24198c2fd5a2783b40f5d5af66cb31732fa|docs/strategy.md, docs/risk-management.md, docs/daily-workflow.md, docs/tradingview.md (full)|STR-1–6|N/A|Explicit micro BOS, alternative not confirmed by primary failure, prior risk 25 and 09:25–11:00 user preference; comparison updated|Resolve conflicts with v1.3, not silently adopt|
PR24 vs PR34 identical signed_snr.py blob 82378d5cdab43957774f3676256b31fe93f3edd4, test_signed_snr.py 464d663af1257b4cf6b6d5a9dab7b3c2f390deed, contract blob 22ee6ddca72e6fd9330e33ffba255e226d6ab46a and config 2d23e8c3256c0c26d1e454b7709fc17682a1e6c3. PR26 engine blob 06b34eecf9d84967d5f1cb7a4526ce27f84af436 vs PR34 fe336542831ca806654a1d92c84b43a8f24ad34b; actual source comparison finds added optional publication_clock and final timestamp gate only; test blob identical f747c6b8165cb0a9ccb1d7202835c163d62518b0. Tests execute PR34, not separate PR24/26 environments.

|src/sessions.py|enrich_with_sessions, required_session_coverage (292–573,727–866)|STR-7,DATA-3,STR-4|tests/test_sessions.py not inspected|ET/DST-aware exact current session coverage, developing extrema, prior RTH levels; F-009 entry-window conflation|Holiday/partial prior session and tests|
|src/displacement.py|enrich_displacement_components (330–758)|STR-2/3,STR-7|tests/test_displacement.py not inspected|Causal body/range/streak/close/volume/structure/FVG features; score separate from signed ATR|Settings, coverage and independent richer break test|
|src/swing_lifecycle.py|enrich_swing_lifecycle (11–255)|STR-2/5|tests/test_swing_lifecycle.py not read|Forward protected/weak classification, resets on numeric swing change|Same-price pivot identity, tests|
|src/dol.py|_decision_time,_registry_candidate_snapshots,_fvg_candidates,_rank_targets,_respect_nearest_liquidity_obstacle,calculate_dol_row,enrich_draw_on_liquidity (358–569,687–977)|STR-1/6,STR-7|tests/test_dol.py not read|As-of event removal, closest intact target, neutral if insufficient; legacy min distance|Directional score and source definitions, independent tests|
|src/confluence_zones.py|_known_times,_normalize_as_of,_visible_frame,build_confluence_zones initial (118–212,742–860)|STR-6/7|tests/test_confluence_zones.py not read|Filters by nominal availability; relies on completed caller, detailed scoring not inspected|Candidate and cluster scoring/identity|
|src/live_first_app.py|create_app worker, lifespan, state/health, main (1–134)|DATA-1–4,SEC-1, operational|test_live_first_runtime.py partial prior|Explicit provider expiration, loopback CLI, worker blocks correction/mismatch, serial calculation, storage opt-in|Workspace/security/browser, actual Windows runtime|

### Further source review, pinned PR34 (same SHA)
| Path | Symbols / lines inspected | Requirements | Tests | Result / findings | Outstanding |
|---|---|---|---|---|---|
|src/projectx_client.py|all 1–616: env, UTC parsing, HTTP, contract selection, normalization, freshness, read-only REST client, historical chunking|DATA-2/3/4,SEC-1|original tests not inspected|10-day chunks under 20k nominal minute limit, sorting/dedup, bounded retries; generic legacy errors may include provider body but ReadOnlyREST sanitizes; no current provider call|legacy CLI security separately, original tests|
|src/live_projectx.py|remaining 1–48,137–195,240–257,575–580; reviewed 196–574 again|DATA-2–5,SEC-1|independent parser/store tests passed; further runtime probes pending|Fixed TLS market endpoint, no UserHub; allowlist, 23h token refresh, 1s REST spacing, 429 floor, exact MNQ identity, single event poll F-012|real provider authorization and burst behavior; all original tests|
|config/sessions.yaml|full file|STR-4,DATA-3|none directly|Fixed ET schedule and explicit closure policy; new entry window separate in config, inherited score conflates F-009|calendar/holiday approval|
|scripts/projectx_live_diagnostic.py|main full|DATA-4/5|owner reported diagnostic only|sanitized counters; success requires quote, trade and any completed history, not freshness or warmup adequacy|independent provider evidence unavailable|
|requirements-live-projectx.txt|full|SEC-1|dependency installation CI|websocket-client only optional dependency, no order SDK|supply-chain review later|
|src/fvg_state.py|_structure_context,_displacement_context,track_fvg_lifecycle_fast (144–538)|STR-2/7|S-004 helper probe passed|starts after creation, timestamps by bar availability, bounded lookahead scan materialized as-of; raw fields not masked|exact same-object retest and end-to-end consumer|
|src/confluence_zones.py|_candidate_from_column,_collect_candidates,_cluster_candidates,_zone_side,_reaction_metrics,_reaction_score,_volume_reaction,_displacement_away,_htf_alignment,build_confluence_zones remainder, directional confluence functions (1–117,213–1660)|STR-4/6/7,PROV-2|new focused probes pending|source categories deduped, ranked score/distance; F-010 timestamp identity and F-011 stale active FVG|full engine positive paths, original tests|
|src/market_state.py|_confluence_snapshot,_status,build_market_state projection (203–265,400–440)|STR-4/6|new probes pending|top-ten confluence truncation; strongest side projected, possible old boundaries F-011|full tests|

|src/live_contracts.py|remaining 1–147 and 449–end: canonical JSON, digest, identity, instrument and tick validation, sequence/revision, visible publications, drawing export, risk, recorder event/sequence|CON-1–3,PROV-2, recording/replay/security (later batches)|original contract tests not inspected|detached validation, strict metadata, same-session monotonic publication and revision lineage; topstep pure export and fresh gate; risk Decimal USD; recorder explicitly resolves event references separately|JSON schema parity, recorder reference enforcement, independent contract adversarial tests|


## Batch 3/4 initial source inspection at pinned PR34 027108f2ab62acfc59a7cb6c97bf6b51968882ec
| Path | Symbols / lines | Coverage | Result / remaining |
|---|---|---|---|
|src/session_storage.py|1–230,231–363,421–709; snapshot append partially reviewed (output truncated)|B3 recording, recovery, causal reads, export|SQLite WAL/FULL, lock, transactional append, digest checks, immutable triggers, receipt visibility, exact bundle refs; F-013; finish snapshot append and existing tests|
|src/session_storage_v1.sql|full|B3 schema|unique IDs/sequence/revisions, FK/indexes, explicit active sessions and gaps|
|src/trading_journal.py|full|B3 manual/import, Decimal FIFO, risk, corrections, association|unknown fees propagate, FIFO partial allocation, actual/replay separation, F-014; S-005|
|src/journal_csv.py|full|B3 import|explicit mapping, exact contract, ambiguous DST rejected, duplicate identity and atomic import; raw row retained (privacy review)|
|src/performance_analytics.py|1–325,377–527,528–575 excerpt|B3/4 finance, cutoff, cohort/equity, excursions|F-015, conservative bounds, unknown net and coverage, entry cohort vs exit-period distinctions; remaining 326–376 and tests|
|src/market_replay.py|full|B4 replay|sequence+publication cursor, blind hides analysis, explicit reveal, synthetic-only; event availability used|
|src/blind_practice.py|1–501|B4 simulator|checkpoint transactions, no rewound edits, sticky hindsight, order model, uncertainty blocks, F-016|
|src/trading_coach.py|full|B4 coaching|decision snapshot association not user awareness, plan timing, explicit review scopes, immutable reviews, deterministic assessments; education implementation pending|
|src/coach_replay.py|full|B4 coach adapter|explicit post-practice reveal, attempt provenance, S-005; original tests partial|
|src/dashboard_workspace.py|540–588,775–825|B3/5/6|manual simulator edit guard, optimistic record revision, synthetic-only recorder, no-store/bounded POST; full integration/security pending|
|src/dashboard_practice.py|71–237|B4/5|dedicated synthetic directory, filtered projection, explicit finish, seek guard; routes/browser pending|
|tests/test_session_storage.py|1–180|B3|immutability, idempotence, revisions, rollback, gap/cross-contract; remainder pending|
|tests/test_trading_journal.py|1–170|B3|long/short, partial fills, missing fee, correction, category and snapshot cutoff|
|tests/test_market_replay.py|1–115|B4|blind/sequence/speed/review tests; remaining pending|
|tests/test_coach_replay.py|1–115 (full if shorter)|B4|explicit reveal, ambiguity, unverified manual fill guard; correction case missing|
|tests/test_performance_analytics.py|1–115|B3/4|equity, partial exits, unknown fees, cutoff and plans; remainder pending|
|trade-brain 5144e84397756e56b7293ab0cb454ef09edaf6df / 20-Architecture/Trading Coach and Session Review.md|full|B3/4|original requirements for capture, no provider storage without permission, actual fills, scale-out excursions, separate hindsight, educational evidence|


## Batch 5/6 and remaining 3/4 inspection
|Path|Inspected scope|Result / limitation|
|---|---|---|
|src/session_storage.py|364–420 snapshot append|atomic snapshot+event, exact digest, revisions latest cutoff, idempotence|
|src/performance_analytics.py|326–376 execution summary, behavior|coverage-aware rates, descriptive same-setup reentry, no causal inference|
|src/coach_education.py|full|cutoff/completed evidence, recorded vs reconstructed labels, exact constrained catalog; original tests pending|
|src/dashboard_workspace.py|full 1–825|private store, typed projections, user-confirmed journal writes/revision checks, category gates, preview token, request budgets, no-store, same-origin POST; local trust boundary only|
|src/dashboard_practice.py|71–237 + earlier route review|synthetic isolated mode, explicit reveal/hindsight, no ordinary workspace access|
|src/dashboard_projections.py|full|typed envelopes; raw engine snapshots retained; no frontend financial calculation|
|dashboard/src/contracts.ts|full|strict SNR thresholds, partial receipt checks, F-019|
|dashboard/src/main.tsx|full relevant chart, overlays, polling, scenario cards, export|F-018/020; stale feed gate; export disabled integrated mode|
|dashboard/src/workspace.tsx|first 18k chars: typed helpers, historical projection, journal editor and CSV, preferences start|actual vs replay UI/category guards, explicit confirmations, unknown display; remaining modules not fully read|
|dashboard/src/practice.tsx|full|isolated explicit commands, cursor/reveal, read-only controls|
|dashboard/export_fixtures.py, package.json, playwright.config.ts, tests/dashboard.spec.ts|fixture generation, scripts, config and existing test review|manual fixtures not engine parity; independent browser tests pending|
|Topstep PR1 0b0accf: diagnostic/manifest.json, probe.js, popup.js, security doc|full relevant read-only diagnostic and permissions|only scripting/Topstep hosts; bounded type checks incomplete S-006; original written approval absent, P01 actual compatibility unknown|
|Topstep PR1 0b0accf: live_first/export.py, sync.js, dependencies.json|full|synthetic exact identity, stale/invalidation checks, private owned drawings, no real chart adapter. Existing CI logs verified separately|
|Original regression test inventory|32 test files scanned for fixture/mock/dependency/IO boundaries; selected synthetic tests scheduled|not all assertions substantively inspected or executed; no entire-suite coverage claim|


|Path|Additional scope|Evidence|
|---|---|---|
|dashboard/src/workspace.tsx|remaining FeatureWorkspace, filters, session cursor, guided playback, coach history and preferences|reviewed 105–154; request generation guards, editor key/reload race hypothesis F-021; historical context explicit|
|scripts/check_dashboard_workspace_browser.py, scripts/check_dashboard_practice_browser.py|full|actual final-head CSV failure and unexecuted subsequent stages; independent synchronization rerun planned|
|.github/workflows/verify-dashboard-workspace.yml, .gitignore, .env.example (keys only)|full workflow/ignore and env name inventory|Windows and Linux checks; private artifacts ignored; legacy env keys present; no secrets retrieved|
|docs/LIVE_FIRST_COMPONENTS.json, docs/LIVE_FIRST_DASHBOARD_FEATURE_DEPENDENCIES.json, integration/dashboard handoffs|full relevant provenance and startup sections|actual GitHub compare ancestry verified, local patch unavailable|
|src/live_first_app.py, src/live_first_runtime.py, src/dashboard_workspace.py SyntheticRecorder/install_workspace|re-reviewed worker/lifecycle/guard|loopback, fail-closed optional store, sticky failure, shared lock/contention risk; operational probe pending|

## Final handoff additional source inspection / evidence
|Repo/ref/path|Functions or section|Req/test and result|
|---|---|---|
|trade-alerts 027108f2ab62acfc59a7cb6c97bf6b51968882ec src/journal_csv.py|_prepare (31–84), preview/import (128–143)|FIN-04 SEC-03; F-024 independently reproduced raw field in preview and persisted data|
|same src/trading_journal.py|fill_data, provenance on fill/correction|F-024 preservation; F-017 existing correction boundary|
|same src/dashboard_workspace.py|create_trade, fills, csv_options/key, preview/import (590–690)|F-024 preview-token and local GET/import propagation; no external transfer|
|same src/dashboard_practice.py|Command, IsolatedPractice.history/project/command, create_practice_app middleware|HIST-06 REP-02 SEC-01; multi-client alternate TF/seek/exposure/stale attempt and origin/body guards tested 49438188737|
|same src/live_first_app.py|TrustedHostMiddleware, /api/state|Actual synthetic TestClient no-lifespan host/no-store probe passes|
|same config/sessions.yaml, config/strategy.yaml:310–390|exact legacy session, displacement, structure, room, scoring defaults|D05–07/12/18 source candidates, not approved new live rules|
|same docs/LIVE_FIRST_SIGNED_SNR.md, LIVE_FIRST_DATA_CONTRACTS.md, LIVE_FIRST_ROADMAP.md, HISTORICAL_INSTRUMENT_AUDIT.md|reference/contract/roadmap and archived provenance limits|Master/coach/contract decisions reconfirmed; no actual old data downloaded or experiments run|
|trade-brain 5144e843... master + coach; trading a660e241... docs/strategy.md,risk-management.md,daily-workflow.md,tradingview.md|full documents re-opened|D01–27 source reconciliation|
