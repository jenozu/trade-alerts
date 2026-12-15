# Remediation master plan — final actionable audit handoff
**Preparation only. No agent has been activated, no production work started.** Audited PR34 027108f2ab62acfc59a7cb6c97bf6b51968882ec; audit-only PR35. No Claude publication visible at branch inventory check; user is preparing it. Audit baseline remains immutable. Recommendations require owner authorization; preserve historical research. Source authority: STRATEGY_OWNER_DECISIONS.md, detailed findings, REQUIREMENTS_MATRIX.md and INDEPENDENT_REVERIFICATION_CRITERIA.md.
## Workstreams and assignments
|ID|Workstream|Finding/requirement scope|Activation / dependencies|Standalone prompt|
|---|---|---|---|---|
|W01|Market data and runtime — publication review first|F-001, F-005, F-006, F-007, F-012; REC-04 interface, DATA-01–09, ENG-02/03; E-001–003|HOLD implementation; no duplicate work; Claude publication branch and exact head (not visible at audit checkpoint); D18/D20/D27, W02 contract and W04 recording interface.|[Prompt](agent-prompts/W01_market-runtime-publication-review.md)|
|W02|Strategy fidelity, canonical contracts and provenance|F-002, F-003, F-004, F-008, F-009, F-010, F-011; S-001/003/004; STR-01–13, CON-02–04, ENG-01|Policy gate — design/golden fixtures first; Approved D01–D20 as applicable, W01 receipt/epoch interface, W03 completed indicator interface, canonical schema freeze before W06/W08.|[Prompt](agent-prompts/W02_strategy-contract-provenance.md)|
|W03|Signed SNR and timeframe parity|SNR-01–05; aggregation boundaries, D19/D20, F-003 interface, daily wire portion F-020|Oracle preparation allowed after activation; genuine parity blocked until Pine export; Owner original Pine and matched export; W01 approved observation boundary, W02 versioned contract, D18–20.|[Prompt](agent-prompts/W03_signed-snr-and-timeframes.md)|
|W04|Recording continuity, journal integrity and CSV privacy|F-013, F-014, F-017 ledger portion, S-007 privacy; REC-01–04, FIN-01–05|Independent of live feed fix, after authorization; Agree W01 receipt/gap API, W05 ledger/provenance schema, W06 DTO contract; owner D24, genuine CSV schema and retention permission separate.|[Prompt](agent-prompts/W04_storage-journal-csv.md)|
|W05|Causal replay, financial analytics and coaching|F-015, F-016, F-017 consumer; REP-01–05, FIN-06–10, COA-01–03; historical integrity|Model/oracle design now; implementation gated on ledger and approved assumptions; W04 accepted ledger/correction lineage, W01 actual receipt semantics, D21–24; W06 projection seam. W02 immutable policy/snapshot evidence.|[Prompt](agent-prompts/W05_replay-analytics-coach.md)|
|W06|Dashboard correctness, usability and original browser harness|F-018, F-019, F-020, F-021, F-023; UI-01–08; frontend history/privacy|Noncontract UI/harness can proceed independently after activation; W02 canonical drawing/schema freeze, W03 daily/TF interface, W04/W05 DTO patches; W07 packages/lock; D25 owner UX and scope.|[Prompt](agent-prompts/W06_dashboard-and-browser.md)|
|W07|Dependency remediation and local security boundaries|F-022; S-006/007 coordination, SEC-01–05, test warning/toolchain and architectural risk|Advisory investigation independent; upgrades after activation; W06 browser tooling; W01/W04/W05 security-related source owners; W08 separate extension; coordinator-approved supported version matrix.|[Prompt](agent-prompts/W07_dependency-security.md)|
|W08|TopstepX synthetic drawing synchronization and P01 gate|S-006, TOP-01–03, F-018 canonical projection interface, P01 permissions/ownership|Synthetic-only remediation; real compatibility blocked on owner; W02 canonical schema/drawing projection and contract pin; owner P01 written permissions and sanitized diagnostic. D25/26.|[Prompt](agent-prompts/W08_topstep-drawing-only.md)|
|W09|Coordinator integration and independent re-verification|All F-001–023, S risks, 25 scenarios, OPS-01–08, final traceability and merge gates|Acceptance only after candidate staged and independently reviewed; Accepted workstream exact SHAs and reviewed Claude publication; W02 versioned policy/contracts, W04 migration, W07 dependencies, external owner acceptance gates.|[Prompt](agent-prompts/W09_integration-independent-acceptance.md)|
## Release milestones and sequencing
**M0 baseline and owner inputs:** Review Claude publication first, independent residual map. No new W01 coding before review. Record owner-approved D01–D27 (defer explicitly where scope permits), golden candle definitions, exact contract and reference, dependency/staging pin. No real recording or P01 mutation. Assign independent W04/W06/W07/W08 work only on explicit activation; W02/W03/W05 prepare scoped specs/tests.
**M1 reliable offline engine and canonical wire:** W01 accepted data/runtime, W02 approved causal strategy/contract and provenance, W03 signed oracle; demonstrate fresh exact MNQ mock input, correct 4-direction OHLC paths, failure/sweep-only/no entry when stale or provisional, recovery epochs, no future leakage. Real Pine parity still external if not available; scope synthetic only. W06 canonical consumer; W07 supported dependencies.
**M2 durable journal/replay/coaching:** W04 immutable recovery and correction ledger, W05 separate modeled vs recorded replay, quantity-aware excursions and coach evidence, W06 actual browser all workspaces/restart. Verify no private data retention beyond rights. W08 synthetic line-only ownership adapter independently. W09 cross-layer tests, 25 cases, source versions and coverage.
**M3 personal observation-only acceptance:** Only after M1/M2 gate as applicable, owner-approved local Windows benchmarks, genuine Pine/CSV, ProjectX read-only exact contract/freshness/reconnect/rollover, retention if desired, authorized Topstep P01. Observation-only shadow sessions proposed; no trade execution or profitability claim.
**M4 final release decision:** W09 reports candidate scope, blockers, independent exact-tree evidence, corrected original CI, advisory closure, owner acceptance. Keep blocked real recording/Topstep optional if explicitly scoped out; do not call unavailable features approved. Overall daily reliance requires strategy/feed/operational gates, not aggregate score. No merge until explicit owner authorization; coordinator recommends combined ancestry-preserving merge, not individual ancestor PRs.
## Finding ownership and closure evidence
|Finding|Owner|Severity / evidence type|Independent gate|
|---|---|---|---|
|F-001|W01 with W02/W04|P1 reproduced recovery rejection|V-001|
|F-002|W02|P1 legacy strategy restriction|V-002 D15–17|
|F-003|W02 with W03/W01/W04|P2 provenance|V-003|
|F-004|W02|P1 sequence shortcut|V-004|
|F-005|W01 reserved|P1 partial quote rejection|V-005|
|F-006|W01 reserved|P1 batch trade rejection|V-006|
|F-007|W01 reserved|P1 operational gap boundary; owner external report|V-007|
|F-008|W02|P1 invalidation mismatch|V-008|
|F-009|W02|P1 premarket gate|V-009|
|F-010|W02|P1 scenario ID churn|V-010|
|F-011|W02|P1 stale FVG|V-011|
|F-012|W01 reserved|P1 throughput/latency|V-012|
|F-013|W04 with W01|P1 clean recording gap|V-013|
|F-014|W04|P2 chronology|V-014|
|F-015|W05|P1 coverage gap|V-015|
|F-016|W05 with W01/W04|P1 recorded/practice timing|V-016|
|F-017|W04 original ledger; W05 consumer|P2 provenance|V-017|
|F-018|W06 with W02|P1 overlay mismatch|V-018|
|F-019|W06 with W02|P2 decoder|V-019|
|F-020|W06 with W02/W03|P2 daily and manual drawings missing|V-020|
|F-021|W06|P1 original harness failure; independent browser already passed|V-021|
|F-022|W07|P1 dependency advisory gate|V-022|
|F-023|W06|P2 observed usability|V-023|
|S-001/003/004|W02|Bounded helper/contract observations; full impact not demonstrated|V-S001/003/004|
|S-006|W08|Bounded diagnostic sentinel observation|V-S006|
|S-007|W04 with W06/W07|Unmapped raw CSV retention concern; final probe evidence in TEST_EVIDENCE|V-S007|
|S-002, S-005|W02/W04/W05|Superseded by F-008 / F-017; no double count|V-008/017|
|E-001–003|W01 review|Owner-reported observations; not independently verified local fix/data|Publication review + V-005–007|
Additional acceptance-only gaps: genuine SNR parity W03; exact personal Windows/live W01/W09; real recording permission W04/W09; genuine CSV W04; actual Topstep P01 W08; independent 25 scenarios W09. No new issue IDs for external evidence alone.
## Cross-workstream delivery contract
Each workstream records: owner approval/activation, exact base and upstream dependency SHA, target file list, policy decisions, compatibility and migration, changed code plus tests, actual before/after and independent oracle, CI logs, warnings/skips, residual scope, explicit proposed closure. Independent verifier tests exact candidate separately. Old baseline reproductions preserved; a failing baseline defect test can be evidence of a fix only if a new positive test proves expected behavior. Never close by author claim or commit existence. Detailed per-finding pass/fail criteria in INDEPENDENT_REVERIFICATION_CRITERIA.md. Coordination and conflict protocol in BRANCH_COORDINATION_PLAN.md.

Final update: F-024 (P2) confirmed and supersedes S-007, owner W04 with W06/W07, gate V-024 = V-S007. All 24 numbered findings assigned; same W04 agent prompt applies. 64 independent probes, no remediation started.

## Final original-strategy reconciliation priority update
29 owner decisions: D01–27 retained/refined; D28–29 new distinct A-priority questions. W02 must include approval of internal entry-zone PD/no-man's-land and causal HTF supply/demand policy before strategy/contract freeze. Historical displacement-created FVG/OB and exact candidate retest origin, failed-break reclaim, structural target order and mandatory vs optional confluence refine existing F-002/004/008–011/S-001/003/004 scope, not new findings. M0 owner decision and golden-case approval updated; M1 W02 canonical engine goldens include R-LOC/ORIGIN/HTF/MANDATORY/TARGET/RECLAIM. W03 retains current signed indicator and reference parity, resolves policy only through W02; W04/W05/W06 handle approved scenario-bound read-only management evidence (R-MGMT) in existing M2 ledger/review/consumer scope. W09 independently applies R-cases under existing gates. W01 remains publication review-only before overlap. No new workstream, no new production activation, no changed severity/score/merge sequence. See ORIGINAL_STRATEGY_RECONCILIATION.md.