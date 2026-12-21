# Consolidated application handoff: M01-M07

Branch `integration/m01-m07-consolidated-20261221`. Draft PR to `main`. **Not merged. `main` is untouched.**

## What it contains

| Source | Content |
|---|---|
| PR68 (`77a6355`) | unified application, M01-M07 on synthetic data |
| PR69 (`8c15d44`) | shared read-only market-data service, Phase 2 corrections (M01, M02, M04) |
| PR71 (`2e4da53`) | M03 premarket report and M05 context on the shared service |
| PR70 (`d1a3807` and later, code `1028573`) | M06 journal and M07 analytics completion |

PR68 and PR69 are inside PR71, so the branch is PR71 plus PR70 (one merge, no conflicts, no file changed by both sides) plus the consolidation commits below. Nothing was lost: every earlier branch is unchanged on GitHub.

## Consolidation changes

- **One launcher:** `START-UNIFIED.bat` (menu: S synthetic, P ProjectX practice; or `synthetic` / `practice` as an argument). Practice keeps the typed authorization phrase, port 8880 and its own journal folder.
- **One setup:** `SETUP-UNIFIED.bat` (`core` skips the test browser). Reuses an existing `.venv`; does not touch `.env`, journals or logs.
- **One verification:** `TEST-UNIFIED.bat` (`full` adds the whole suite). Prints `PASS` or `FAIL` and sets the exit code.
- **Retired (folded in):** `START-PHASE2.bat`, `START-PHASE2-PRACTICE-PREPARED.bat`, `START-PROJECTX-PRACTICE.bat`, `TEST-PHASE2.bat`, `SETUP-MVP3.bat`, `START-MVP3.bat`, `TEST-MVP3.bat`. Still in git history.
- Version string `1.0.0-rc1` (was `0.3.0-phase3`); stale "M01/M02/M04" wording corrected.
- Guide: `docs/CONSOLIDATED_APPLICATION.md`. Older handoffs still name the retired scripts; they are historical.
- Workflow `verify-consolidated-m01-m07.yml`: the real Windows scripts on a clean runner, plus the full suite and browser checks on Linux.

## Evidence

- Phase 3 practice test: `docs/verification/2026-12-21-phase3-practice-test.json`. The report's commit `2e4da53c`, unmodified, is the Phase 3 head, and its code fingerprint `bcf07518e5a6` was recomputed from a git archive of that commit and matches.
- Between the tested build and this one, only M06/M07 journal and analytics code changed (plus version and wording). M01-M05 logic is unchanged, but **this integrated build has not itself been run against practice data**; activation is owner-only.
- Combined-tree checks run locally (Windows) at the consolidation commit: `TEST-UNIFIED.bat` PASS (57 unittest, 266 pytest, seven-tab browser check, standalone checks, M06/M07 walkthrough inside the unified app, export from the dashboard frame).
- CI results are recorded in `docs/verification/2026-12-21-consolidation.json`.

## Preserving the owner's data

- The unified journals (`%USERPROFILE%\.trade-alerts\unified`, `unified-practice`) are reused. On first open each is backed up to `<data>/backups/` and gains the `practice` trade category. Close any running older copy first.
- `.env`, `.venv`, logs and the untracked `windows-tests/` folder are not modified by checking out this branch.
- No real journal was opened by the verification runs (temporary folders only).

## Still open

| Item | Needs |
|---|---|
| Owner review and approval of the combined build | owner |
| A supervised practice run of this integrated build (`START-UNIFIED.bat practice`) | owner |
| M03 structure observations and ordered scenarios; M05 setup confirmation | owner strategy decisions (see the Phase 3 handoff) |
| Real broker CSV mapping, journal encryption, D06 independent audit | see the MVP3 handoff |
| Local-only refs and a stash from 2026-12-14 (listed in the Phase 3 final handoff) | owner review before any push or cleanup |
| Earlier open PRs (#49-#66 etc.) and the `modular` base | owner decision on what to close after merge |
