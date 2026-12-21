# Phase 3 final coordinator handoff: consolidation

2026-12-21. Stream: M01-M05 on the shared market-data service.
Nothing merged to main. No integration performed; that awaits coordinator authorization.

## Branch state

- Branch `phase3/m03-m05-shared-data-20261221`, draft PR #71, stacked on PR #69
  (`8c15d44`), which is stacked on PR #68 (`integration/m01-m07-unified-20261219`).
- Code reviewed at `83e8852`; every later commit is documentation or evidence.
- CI run 50880168951 passed on `afe4524` (last code commit). Full repository suite
  not run on this branch.
- Details and test criteria: `2026-12-21-phase3-m03-m05.md`.

## Not complete

- **M03**: no market structure observations and no more-likely/less-likely
  scenarios. Outstanding requirement; ordering scenarios also needs a rule
  (C01 D11/D12).
- **M05**: setup confirmation unavailable until seven strategy decisions are made.
- Owner's supervised M01-M05 practice test has not run. Phase 2 M01/M02/M04 passed
  on real practice data; M03/M05 have not seen real data.

## The other stream: MVP3 (PR #70)

`mvp3/journal-analytics-completion-20261221` at `1028573`, from `12f24d8`.

- Trial merge with this branch: no conflicts; no file changed on both sides since
  the common base. 136 focused tests and the seven-tab browser check passed on the
  merged tree at `d1a3807` (`../verification/2026-12-21-phase3-consolidation.json`).
  It then advanced to `1028573` (test and walkthrough changes only): still no
  conflicts, and the unified M06/M07 walkthrough and seven-tab browser check passed.
- MVP3 does not contain `8c15d44` (Phase 2 presentation corrections). This branch
  does, so consolidating both keeps them.
- MVP3 migrates an existing journal database on first open, after backing it up to
  `<data>/backups/`. Older builds will not list practice trades. Affects
  `%USERPROFILE%\.trade-alerts\unified` and `unified-practice`.
- MVP3's future `strategy_context` hook does not depend on M03/M05.
- MVP3 may still be moving: re-check its head before consolidating.

## Proposed consolidation (not performed)

Order: #68, #69, #71, then #70; verify the combined tree after the last.

| Purpose | Keep | Fold in or retire |
|---|---|---|
| Setup | `SETUP-UNIFIED.bat` (add `requirements-live-projectx.txt` as an option) | `SETUP-MVP3.bat` |
| Primary launcher | `START-UNIFIED.bat`, offering synthetic or practice (practice keeps typed activation and its own journal folder) | `START-PHASE2.bat`, `START-PHASE2-PRACTICE-PREPARED.bat`, `START-PROJECTX-PRACTICE.bat`, `START-MVP3.bat` |
| Verification | `TEST-UNIFIED.bat`, running the Phase 2, Phase 3 and MVP3 tests | `TEST-PHASE2.bat`, `TEST-MVP3.bat` |

Also at consolidation: one version string; the practice launcher's banner still
says "M01, M02 and M04".

## Preserve on the owner's machine

- `.env` in the repository folder (ignored by git; never read or published here).
- Journals and logs under `%USERPROFILE%\.trade-alerts\`.
- `C:\Users\andel\Projects\Trading\trade-alerts` is the main working directory. It
  is currently on this Phase 3 branch; local `main` is behind `origin/main`.

## Work that exists only on this machine

Not from this stream and not pushed (public repository; needs a review first):

| Ref | Commits not on any remote | Last commit |
|---|---|---|
| `local/integration-2026-12-14` and `recovery/local-integration-dec14` (same head `51c0531`) | 11 | 2026-12-14 |
| `recovery/claude-detached-254120e` (`254120e`) | 4 | 2026-12-14 |
| `stash@{0}` "Recovery - Dec 14 local integration changes" | stash | 2026-12-14 |

Other registered worktrees of this repository had no uncommitted changes and no
other unpushed commits at the time of the check. `windows-tests/` (untracked here)
matches `origin/qa/windows-module-runner`; its one results file is now
`../verification/2026-12-19-windows-module-runner-results.json`.

Do not delete any worktree until the refs above are reviewed and preserved and the
consolidated application is verified.
