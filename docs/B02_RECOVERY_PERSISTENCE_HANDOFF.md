# B02 / MVP1 — Recovery and retrospective persistence handoff

Status: HOLD; documentation/tooling recovery only. No merge, provider access, production activation or policy approval.

## Checkpoints
- Coordinator: trade-brain handoff/gpt-coordinator-2026-12-17, 70-Project-State/GPT-Handoff-2026-12-17/MASTER_HANDOFF.md.
- PR52 baseline 244baec15447b6602c9ae3a2fc1748c0ee4a99b9. Historical Linux 1340 passed; coordinator reported Windows 1339 passed, 1 skipped. Not candidate evidence.
- Provenance correction 0ba4b3deeddb0e98e46311f2e0083156b7205373.
- Candidate cb2be18603bcef489a158db2480ea1fc017eb071, recovery/b02-d1-d2-WIP-unverified-cb2be18; PR54, issue53. Two commits ahead of PR52, four changed files: src/live_first_runtime.py, tests/test_b02_context_first.py, tests/test_linked_derivation.py, tests/test_isolated_rollover_check.py.
- Preserve candidate ref unchanged. Persistence branch docs/b02-recovery-persistence starts at candidate; runner commit 05e30b4ae8ff1a60f013e423a6952c44a255e1bf.

## Recovered conversation artifacts
B02_Recovery_Review.md: substantive review and historical evidence consolidated here, not duplicated verbatim because its execution status and instructions are obsolete.
B02_Verify_Windows.ps1: superseded initial runner; not published as a second executable. It used an automatic variable Args and had setup/error-reporting risks.
B02_Verify_Final.ps1: recovered as scripts/B02_Verify_Final.ps1 with minor static hardening (missing JUnit is failure, explicit ref construction, review package before sharing). Not executed or PowerShell syntax-certified. No ZIP/CSV/Python output or local results package found in mounted workspace. No local git working tree available. Original user-supplied strategy/chat files excluded; repository is public.
No application changes by this agent. Existing B02_INDEPENDENT_READINESS.md and existing tests retained. No claims of runtime acceptance.

## Source review
D1: busy preview deferral now requires Publication.get() to return a bundle. Expired bundle permits independent context. Original lease, epoch/current-ID guards remain. Verify provider/completed deadlines and expired lease interleaving. Earlier handoff reported D1 passing in 18 tests; not independently reproduced at that time.
D2: unchanged observation crossing minute calls block(awaiting_new_observation), restores was_blocked to preserve engine/session. Review restoration outside writer lock, concurrent worker and true unhealthy reset; long synthetic lease alone does not establish live receipt expiry. Repeated polls must not renew old observation.
Provenance: private Git index/commit-tree records exact CRLF working bytes with core.autocrlf=false, without weakening production hash verifier.
B03 structural_evaluated absent from delta. Do not infer evaluated empty from missing category; explicit per-category state and snapshot provenance needed.
No expiry extension, provider, listener, chart mutation, calendar activation or broad C03 changes in delta.

## Evidence ledger
PR52 workflow 50142105606: pytest and b02-focused succeeded, Windows provenance failed. Other historical journal/performance jobs reportedly printed passes then cancelled; cancelled jobs are not successful workflows. Zero-step failures are not demonstrated test failures.
PR54 triggered workflows 50201510796 and 50201510747. At audit check: windows-provenance and contextual-runtime jobs succeeded; contextual browser and focused timing passed. Signed SNR, remediation, contracts and focused integrated runtime steps succeeded. B02-focused and both full suites still running. These are hosted PR results, not yet independently verified exact checkout tree. Verify checkout logs/tree and JUnit counts before acceptance. Do not manually repeat successful exact-tree checks. Existing workflows schedule duplicate full suites automatically.
No Windows PC execution evidence. Separate independent reviewer verdict outstanding.

## Owner decisions
1. Healthy quiet-minute engine/session continuity.
2. Optional full-analysis admission based on remaining original lease; no threshold or lease change authorized.
3. B03 per-category structural_evaluated semantics (unevaluated, evaluated-empty, evaluated-selected).
4. CI job split/timeout policy if cancellation recurs; never weaken tests.

## Resume
Inspect PR54 runs and actual checkout SHA/tree, reconcile all cancelled jobs and collect sanitized JUnit evidence. If needed run from existing repository:
powershell -NoProfile -ExecutionPolicy Bypass -File <path-to-recovered-runner>
Use -HostedFullVerified only after independent verification of complete hosted suite at exact candidate tree. Runner creates isolated CRLF checkout, focused groups, optional full suite, JSON and ZIP under HOME/B02-results. Review logs for sensitive data before publishing. Do not publish raw credentials or personal data.
Independent reviewer (not patch author): inspect D1/D2 interleaving, true unhealthy reset, stale/corrected timestamps, rollover/seed, completed/provisional distinction, revision ordering, original lease, atomic publication and CAL01–12 disabled/unwired. Return exact-SHA ACCEPT/ACCEPT-WITH-LIMITS/HOLD with evidence. Coordinator acceptance remains required. B03/B06 isolated preparation only; no shared integration until accepted. No merge.
