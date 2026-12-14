# Trading Coach requirements traceability
Original assignment, sections 1–20. Status is implementation coverage. P = partial/conditional; I = implemented within the listed evidence boundary. Automated verification for all named suites was successful at code/test/workflow checkpoint 3c0eb43c51e6cb533964e7ae40a5082c024fd6fc, CI 49374078552. Passing tests do not certify absent real-world evidence or missing rules.
| Requirement | Location | Supporting tests | Status / limitations |
|---|---|---|---|
| 1–3 repositories, specifications, dependency ancestry | handoff, PR33 | GitHub metadata, CI overlay | I; main #29–31; #32 pinned optional |
| 4 decision quality independent of P&L; market/system/user separation | trading_coach._review | outcome_not_discipline, snapshot_and_isolation | I; viewing never assumed |
| 5 original plan, actual fills, partials, quantities, original/adjusted stops, targets, risk, exit reasons | journal + analytics + _review | outcome_not_discipline, partial_exits_and_unknown_costs, existing journal tests | I; no fabricated fills |
| 5 decision snapshots, confirmation progression, structure, HTF, SNR, liquidity, scenarios | coach_education, _review, period_review | contextual_education, confirmation_publication_progression, snapshot tests | I for recorded fields; missing evidence explicit |
| 5 premature, missing confirmation, late, outside zone, oversized, risk, invalidation, deviations, strengths, valid losing setups | analytics.execution_quality, _review | outcome_not_discipline, snapshot_and_isolation, plan_created_after_decision | P; late/early timing requires specific documented entry window; scenario selection and discretion unknown; no blanket valid-setup judgment |
| 6 decision-time vs hindsight vs reflection, original vs reconstructed, user awareness | _review, coach_education, coach_replay | future_snapshot, future_notes_and_revision, contextual_future, replay_review_gate | I; timestamps and sequence bounded; later journal associations labeled retrospective |
| 7 session date, trade count, gross/net, R, positions, planned risk, drawdown, completeness | period_review + analytics.longitudinal | period_and_goal, existing analytics tests | I; period cashflow vs entry cohort distinct; unknown fees null |
| 7 market context and changes | period_review, confirmation_progress | confirmation_publication_progression | I conditional on explicitly selected recordings; no computed events |
| 7 execution consistent/confirmed/possible/unavailable, strengths, mistakes, educational summary/checklist | _review, _trends, period_review | outcome_not_discipline, period_and_goal | I for supported rules; no unsupported mistakes |
| 8 recurrence: confirmation, size after loss, distraction, frequency, stop, FOMO, early exit, retest, HTF conflict, valid plan | _trends, journal observations, analytics | period_and_goal, structured_ai_personalization | P; counts and coverage for recorded tags/rules; size-after-loss, overtrading and retest require explicit rule/tag; no inference of motivation |
| 9 confirmation, size, risk, adherence, timing, stops, frequency, goals | define_goal, _goal_progress, period_review, replay_progress | period_and_goal, ambiguous_fill_separate_and_progress | P; counts only for supported rules; no arbitrary score or target |
| 10 contextual structure, BOS, CHoCH, sweep, displacement, FVG, reversal/continuation, retest, HTF/LTF, SNR, invalidation, plan | coach_education, scenarios, _review | contextual_education, contextual_future, progression | I for recorded evidence; glossary and scenario family; no event inference, no signal from SNR |
| 11 practice independent/assisted, plans, fills, evidence, reveal, ambiguity, outcomes/comparison | coach_replay | test_coach_replay, PR32 tests | I for explicit reviewed attempts; repeat distinct, no actual-vs-model financial comparison; optional pinned #32 and exact replay–analytics compatibility test |
| 12 five classifications, rule/evidence/time/references/explanation/limits | _review, replay adapter | outcome_not_discipline, missing_execution | I; no aggregate score |
| 13 deterministic authority, optional provider-independent explanations, refs, structured validation, uncertainty, privacy, fallback | coach_education.explain_with_ai, presentation | structured_ai*, adapter_fails_closed | I constrained evidence-section composition and local rendering, not free-text LLM claims; no provider configured or credentials |
| 14 same storage/journal/analytics, cutoffs, revisions, versions, isolation | coach_reviews/coach_goals, save_review, _review | future_notes_and_revision, snapshot_and_isolation | I for core reviews; attempt checkpoint historical wall-clock cutoff unavailable in PR32; live review versions persisted, current explicitly revealed attempt revisions persisted via save_replay_attempt_review |
| 15 dashboard APIs daily/trade/explanations/assessments/trends/goals/history/practice/week/month/checklist/evidence | TradingCoach and handoff | focused coach tests | I backend only; dashboard integration separate, must not expose unrestricted replay queries |
| 16 local Windows/privacy/no orders/strategy/deployment | all additions | Windows CI, mocked provider tests | I scope; user machine/live latency unverified |
| 17 trade/day/week/month, missing analysis/fills/fees, adherence, outcome/discipline, observations, no psychology, evidence, revisions, small samples, isolation, storage/journal/analytics, LLM/adversarial, Windows/full regression | tests/test_trading_coach.py, tests/test_coach_replay.py, CI | named tests + existing compatibility | I test coverage; 21 coach, 154 combined focused, 97 Windows combined, 1021 full combined; no actual history |
| 18 dedicated branch, no merges or rewrite | PR33, pinned CI-only overlay | GitHub ancestry | I; no changes to PR32 |
| 19 engine/reviews/trends/goals/evidence/LLM/interfaces/demo/tests/regression/Windows/handoff/draft PR | src, tests, examples, docs, CI | all above | I/P as itemized; draft not acceptance certified |
| 20 autonomous execution and completion evidence | PR33, handoff | CI logs | I; verified code checkpoint, handoff and draft PR delivered; owner acceptance pending |

## Specific verification and evidence gaps

| Original requirement detail | Implementation / supporting test | Verification | Remaining limitation |
|---|---|---|---|
| 5–6 plan available at decision vs fill | TradingCoach._review; test_plan_created_after_decision | Passed | Late manual associations do not prove user viewed analysis |
| 5–6 partial fills / unknown fees / realized R | TradingJournal, PerformanceAnalytics; test_partial_exits_and_unknown_costs | Passed | No inferred fees or unrecorded execution |
| 5, 12 losing compliant vs profitable violating trade | test_outcome_not_discipline | Passed | Compliance only for evaluated rules |
| 6, 17 no future snapshot / later notes | test_reject_future_snapshot_even_if_adapter_tampered, test_future_notes_and_revision | Passed | No user-awareness claim |
| 7, 9 daily/week/month and goals | test_period_and_goal | Passed | Period entry cohort distinct from cash flows |
| 8–9 behavioural observations, recurrence counts | test_structured_ai_personalization_and_privacy, existing analytics behaviour tests | Passed | No inferred emotions; no unsupported causal claims or overtrading thresholds |
| 10 contextual completed SNR, HTF, sweep, displacement, retest | test_contextual_education_missing_and_recorded, test_contextual_future_observation_and_reconstruction | Passed | No independent event detection, unknowns explicit |
| 10 confirmation progression | test_confirmation_publication_progression | Passed | Change in publication, not an intrabar claim |
| 11 independent vs assisted and reveal boundary | test_replay_review_gate_and_sequence | Passed | Exposure flag not proof of reading |
| 11 ambiguity, repeated practice, goals, category isolation | test_ambiguous_fill_separate_and_progress | Passed | Model assumptions only; no actual P&L comparison |
| 11 execution provenance | test_unverified_external_fill_rejected | Passed | Validated source reference is not a verified broker execution |
| 11, 14 immutable practice review and stale handle | test_saved_attempt_revisions, test_replay_stale_handle | Passed | Current explicit attempt review only; no checkpoint wall-clock history |
| 13 structured AI composition / unsupported claims / failure | test_ai_composes_only_grounded_sections, test_structured_ai_rejects_claims, test_adapter_fails_closed | Passed | Constrained renderer, no free-form factual prose; trusted callback only |
| 13 AI replay decision and hindsight distinction | test_replay_education_package | Passed | Post-practice only |
| 14 evidence IDs / review revisions / category isolation | test_future_notes_and_revision, test_snapshot_and_isolation, test_saved_attempt_revisions | Passed | Immutable records within existing SQLite writer |
| 17–18 combined exact replay and analytics validation | tests/test_replay_analytics_combined.py, pinned PR32 tests, coach CI | Passed | Optional runtime skip; no merge |
| 16–20 Windows/full regression, synthetic demo, documentation | CI 49374078552 | Passed | Local user-machine acceptance and live latency not verified |

Full regression 1021 passed, 1 skipped, 968 warnings, zero failures.
Standalone regression 995 passed, 2 skipped. See handoff for all counts.
