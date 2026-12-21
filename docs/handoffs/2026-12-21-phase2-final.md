# Coordinator handoff: Phase 2 final (2026-12-21)

Branch `phase2/shared-market-data-20261220`, PR69 (draft, not merged), stacked on
PR68. Version `0.2.3-phase2`. This supersedes the two earlier 2026-12-21
handoffs, including their PENDING full-regression entries.

## Delivered

M01, M02 and M04 use one shared, read-only market-data service: synthetic by
default, ProjectX practice only after the owner types the phrase. No order code
path. Details: `docs/PHASE2_SHARED_MARKET_DATA.md`.

## Verification

| Gate | Result |
|---|---|
| Supervised practice retest, commit `3294d6cb` (code `7b04d3e`) | feed, safety, M01, M02, M04 PASS |
| GitHub Actions 50861560832 on `7b04d3e` | full regression, B02 focused, Windows provenance: success |
| Phase 2 CI 50861550160, A06 security 50861560794 | success |

Retest: 6900 completed minutes; SNR on all six timeframes (2.4 s); previous-day,
London, overnight and premarket levels `final` (1.2 s); 8 drawings (1.1 s).
M02 took 2.9-3.4 s per request before the fix.
Evidence: `docs/verification/2026-12-21-phase2-practice-retest.json`.

## Not verified

- M02 level and M01 SNR values against an external chart.
- No traceback after switching tabs, on real data (covered by offline tests).
- Holiday approval on real data; CME's own holiday page was never read.

## Carried forward

- Shortened-session level policy is undecided, so 12-24 levels stay withheld.
- Holidays from 2027-01-18 and the roll to MNQM27 need reviewed entries.
- The parent branch still has its 8 inherited security failures.

The redundant Barchart workflow timeout is recorded separately:
`docs/verification/2026-12-21-barchart-workflow-timeout.md`.

## Next

Phase 3 plan on branch `phase3/m03-m05-shared-data-20261221`:
`docs/PHASE3_M03_M05_SHARED_DATA.md`. Not implemented.

## Presentation corrections (0.2.4-phase2, after the retest)

- SNR bar colour follows direction: neutral is grey for either sign. Value,
  change and slope show an explicit sign and two decimals (M01 and M05).
- M04 in practice mode draws levels only. The demo candles near 20,000 had set
  the scale, squeezing all lines into a few pixels. Labels no longer overlap.
- Practice mode no longer shows synthetic or demo labels on M01, M02 and M04.
- The module frame grows to its content, so only the page scrolls.

Checked offline: `unified.browser_check` (7 tabs, no nested scrolling, M04 draws
lines), `TEST-PHASE2.bat` (47 + 109), screenshots with a fake practice provider.
Not yet seen by the owner on real data.
