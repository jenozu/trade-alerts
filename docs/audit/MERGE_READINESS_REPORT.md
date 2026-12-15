# Merge readiness — pinned 2026-12-14 evidence
**Do not merge any outstanding production PR now.** API comparisons each use base component SHA and head 027108f2ab62acfc59a7cb6c97bf6b51968882ec; original main 8f9b2210eae8425be099f7934ee8c035093a2cf7 is ancestor (57 ahead, 0 behind). PR34 draft, open, mergeable=true, mergeable_state=unstable. Mergeability is not acceptance.
| PR | Original disposition | PR34 commits ahead/behind | Audit recommendation |
|---|---|---:|---|
|22 docs|merged|78/0|retain|
|23 contracts|merged|75/0|retain; semantic evidence binding remediation|
|24 signed SNR|draft|74/0|included, TradingView parity blocked|
|25 dashboard|draft|72/0|included, F-018–021|
|26 analysis|draft|66/0|included, F-001–004,008–011|
|27 provider|draft|73/0|included, F-001,005–007,012|
|28 combined|draft|53/0|included, runtime gates|
|29 storage|merged|67/0|retain, F-013|
|30 journal|merged|65/0|retain, F-014,017|
|31 analytics|merged|60/0|retain, F-015|
|32 replay|draft|52/0|included, F-016|
|33 coach|draft|52/1|executable pin 3c0eb43c51e6cb533964e7ae40a5082c024fd6fc ancestor; latest 01ff66e871d48acf9465d58d3010bcc540004bb1 not ancestor|
|34 combined features|draft|0/0|hold; final-head CI fails actual browser|
|Topstep PR1|draft, other repo|n/a|synthetic-only; separate approval|
PR33 missing commit changes only docs/LIVE_FIRST_TRADING_COACH_HANDOFF.md (+63) and docs/LIVE_FIRST_TRADING_COACH_TRACEABILITY.md (+28/-3), confirmed via compare API. No missing executable dependency observed. PR34's merge test c5449b4fcaf60d03b9d2ad845035b5dc548451c8 parents main + PR34, exact identical tree 6b2fe6a95b94d56fa36d94c2c444ef98f8518e3f. 10 of 11 workflows success; real backend browser failed F-021. Windows job successful.
## Safe sequence (instructions for later authorized remediation, not executed)
1. Fetch and check current refs; record new main and all branch SHAs. Confirm git merge-base --is-ancestor <component SHA> <candidate SHA> for each component; stop if any executable branch differs. Do not reset/rebase shared branches.
2. Use a new remediation branch based on PR34's exact head; review only PR33's two documentation changes (git diff 3c0eb43..01ff66e -- docs/...). Reconcile reviewed documentation in a normal commit, no wholesale unrelated branch import. Keep legacy research unchanged; review git diff main...candidate --stat and names. No historical dataset import, credentials, experiments or unrelated feature changes.
3. Land owner-approved fixes with independent regression tests, rerun exact combined-head full, independent synthetic, Windows, actual browser/restart/optional isolation, provenance and release gates. Review changes against current main before merge; avoid individually merging ancestor draft branches. After approval merge combined production PR preserving ancestry (merge commit, no squash if preserving original ancestry is required); verify main tree, then close superseded ancestor PRs with cross-reference only with owner approval.
4. Separately review Topstep synthetic integration against accepted canonical contract pin and actual P01 authorization; no automatic platform merge or access. Audit PR35 remains draft and separate from production remediation.
