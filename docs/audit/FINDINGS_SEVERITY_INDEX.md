# Normalized finding severity index
Severity per audit §24, not remediation order. All open. F-021 is verification failure rather than confirmed application root cause. P0 requires demonstrated critical impact; no such actual P0 event proven in current scope. P1 normally blocks release, P2 requires fix or explicit acceptance, P3 may defer. No P3 numbered finding in current register. Risk probes remain separately classified, not inflated into production defects. All F entries app 027108f2ab62acfc59a7cb6c97bf6b51968882ec, branch feat/live-first-dashboard-features; Topstep S-006 pinned separately. Detailed expected/actual/path/reproduction/remediation in FINDINGS_REGISTER; test evidence in TEST_EVIDENCE.
|ID|Severity|Confidence/evidence|Blocking|
|---|---|---|---|
|F-001|P1|High, multi-layer synthetic reproduction|Yes|
|F-002|P1|High, planner/spec and independent rejection|Yes|
|F-003|P2|High static code provenance limitation|Yes for reproducibility acceptance|
|F-004|P1|High helper/component reproduction, full entry impact unproven|Yes|
|F-005|P1|High pinned parser repro; live occurrence owner report|Yes|
|F-006|P1|High pinned parser repro; live occurrence owner report|Yes|
|F-007|P1|High static operational gate; real pre-roll gap owner report|Yes|
|F-008|P1|High helper mismatch; full engine invalidation unproven|Yes|
|F-009|P1|High static gate + four absent premarket scenarios, other gates possible|Yes|
|F-010|P1|High independent identity helper chain|Yes|
|F-011|P1|High independent stale FVG helper|Yes|
|F-012|P1|High measured synthetic + deterministic poll ceiling, real throughput unknown|Yes|
|F-013|P1|High synthetic clean shutdown missing gap|Yes for recording|
|F-014|P2|High synthetic inconsistent chronology|Yes for authoritative journal|
|F-015|P1|High missing scale-out/post-exit scope; unknown honestly reported|Yes for complete finance/coach|
|F-016|P1|High synthetic late publication blocks practice|Yes for recorder→practice|
|F-017|P2|High direct journal/coach repro, UI guard limits scope|Yes for simulation provenance|
|F-018|P1|High independent browser repro|Yes|
|F-019|P2|High decoder repro; normal backend trusted|Fix or explicit scope acceptance|
|F-020|P2|High static missing feature|Fix or owner scope decision|
|F-021|P1|High actual CI failure; root cause unproven|Yes|
Totals: P0 0, P1 16, P2 5, P3 0 (21 numbered items including verification blocker). S-001/S-003/S-004/S-006 confirmed bounded interface observations, downstream impact unproven; S-007 static privacy concern. S-002 superseded by F-008; S-005 promoted to F-017. E-001–003 external owner observations, not independent facts. No release approval.

Later checkpoint: F-021 remains P1 original CI/test verification gate, independent browser both jobs now pass; no proven product CSV defect. F-022 P1 dependency scanner matches (release review, no exploit shown), F-023 P2 observed dense synthetic chart/unrounded R display. Current totals P0 0, P1 17, P2 6, P3 0: 23 numbered items, including verification and dependency gates. All open; no P0 incident established.

Final handoff update: F-024 P2 independently reproduced local raw CSV retention, promoted from S-007; no real private data or external leak shown. **Current totals P0 0 / P1 17 / P2 7 / P3 0 = 24 numbered open findings.** S-007 superseded by F-024. S-001/003/004/006 remain bounded interface risk observations. No finding closed.
