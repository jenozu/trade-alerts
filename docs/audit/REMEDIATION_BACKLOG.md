# Prioritized remediation backlog — proposals only
No production modification performed. Priorities below are ordering, not finding severity. Start a separately authorized remediation branch from PR34; use exact acceptance evidence and preserve legacy research.
|Order|Findings|Engineering deliverable and regression gate|
|---|---|---|
|1|F-001,005,006,007|Review owner patch; bounded timestamped per-contract quote merge/batch parsing, receipt-aware missing-bar repair and recovery epoch, explicit approved observation boundary, no stitched data. Test mock expiry, partial/batch/dedup/order, reconnect with late B, exact contract rollover and preserved old snapshots.|
|2|F-012|Separate ingestion from analysis, queue/lag/drop instrumentation and bounded publish; measure 12k synthetic, burst and concurrent historical work; no stale actionable publication.|
|3|F-004,010,011,008; S-001/003/004|Stable source event/zone identity, exact chronological candidate-specific stages and distinct micro BOS, causal FVG lifecycle and invalidation. Tests four true OHLC directions, failed/incomplete/sweep only, same observation, suffix perturb, invalidation/role changes. Owner rules required.|
|4|F-002,009|Separate conditional scenario planner vs entry authorization; owner-approved 0–4 structural targets/stop warnings, premarket 09:25/09:28 and independent preferred/alternative, no unauthorized entries outside window.|
|5|F-003|Exact code/config/data provenance + original Pine matched series; reproducible snapshot and per-frame thresholds/ATR.|
|6|F-013,014,017|Clean/unclean gap audit, transactionally check action chronology, immutable simulator original economics + correction lineage. Regression restart, backdated exit, corrected simulated coach review.|
|7|F-015,016|Approved quantity-aware excursions, distinct post-exit horizon, explicit recorded vs modeled practice; no fabricated receipts/fills. Test scale-outs, publication delays, ambiguity and gaps.|
|8|F-018,019,020,021|Canonical drawing and monotonic validated UI, daily/user drawings with approved contract, real backend journal CSV and all subsequent workspaces/restart. Wait for persisted revisions; diagnose actual failure rather than weaken assertions.|
|9|S-006/007, security/operational|Sanitized diagnostic/report and import minimization, dependency locks/advisories/redacted secret scan, actual screenshot/network inspection, backup/sleep/long-running Windows acceptance. Retention and Topstep approval separate.|
|10|All|Re-run exact combined head independent + original CI, 25 scenarios, Windows local, shadow review; only owner-approved scopes may merge.|
