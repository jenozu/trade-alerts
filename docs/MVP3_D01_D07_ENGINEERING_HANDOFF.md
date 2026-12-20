# MVP3 D01–D07 engineering handoff — M06 Journal & Replay / M07 Analytics

Status: **implemented on isolated draft PR; independent D06/D07 acceptance NOT granted**.
Repository: `jenozu/trade-alerts`. Base: Manus modular app PR61 (`feat/modular-assistant-app`) at `e279303ea336cb625a3620f8b7b0a72237a43a2e`. Head branch: `feat/mvp3-journal-analytics-workbench`. Draft PR: https://github.com/jenozu/trade-alerts/pull/64 . **Never merge or activate this PR automatically.**

## Owner instruction and change isolation
- Own M06/M07 and the new files `app_modular/mvp3.py`, `app_modular/mvp3_server.py`, `app_modular/static/mvp3.html`, and `tests/modular_app/test_mvp3_workbench.py`.
- Preserve the original `TradingJournal`, `journal_csv`, `PerformanceAnalytics`, `SessionStorage`, and their semantics; no MVP1/MVP2 engine edits.
- Restore original PR45 causal replay code, tests and example as byte-identical existing blobs: `src/market_replay.py`, `src/blind_practice.py`, `examples/live_first_market_replay.py`, `tests/test_market_replay.py`. These files were absent from PR61. Exact source PR45 SHA `e43d9106adf9669d982a23cacfd136bef36c9bf5`.
- Add isolated `.github/workflows/verify-mvp3-workbench.yml` on the development branch; no production deploy, live provider recording, account execution, paid services, Coach or historical strategy backtesting.

## Runnable module
Run from repository root in Python 3.12:
```bash
python -m pip install 'tzdata>=2024.1'
python -m app_modular.mvp3_server --demo
```
Open **http://127.0.0.1:8766** on the same machine. The `--demo` flag seeds only synthetic PR45 replay fixture data and does not place a trade. To override local persistence directory, add `--data-dir PATH`; default is `~/.trade-alerts/mvp3` outside the repository. Store no real CSV, usernames, private journal notes or account data in Git. For tests use `python -m pip install -r requirements.txt` and `python -m pytest -q tests/modular_app/test_mvp3_workbench.py`.

## Implemented workflows
- Create isolated actual (manual, explicitly recorded verified metadata), replay or hypothetical trade plans.
- Append manual executions including scale-ins and partial exits; journal computes Decimal FIFO matched MNQ $2/point economics, status, known gross and net, fees and open exposure. Unsupported sequences or tick values fail closed; no derived/broker-verified orders.
- Append descriptive entry/exit review notes and stop changes. CSV preview, exact explicit per-column mapping, atomic import, known idempotency and duplicate conflict logic from PR30, with raw file payload excluded from HTTP response.
- Replay only immutable *synthetic recorded* sessions using original `MarketReplay` and `BlindPractice`: blind, guided and review, step/rewind, resumed attempt, bracket/limit/market simulated orders, partials, ambiguity/no-lookahead protection, persistent checkpoints.
- Analytics use original PR31 report and explicit `category`, with win rate, realized net/gross, expectancy, drawdown, sample size, fee coverage, setup/session/day grouping, and discipline checks. Missing fees and incomplete trades remain unknown; group observations do not assert psychological cause.
- Standalone UI is independent of PR61's in-memory journal demo. Future shared app integration should *mount* the adapter instead of duplicating the authoritative store. Do not connect live feed or write orders.

## Verification evidence
Hosted GitHub Actions workflow: https://github.com/jenozu/trade-alerts/actions/workflows/verify-mvp3-workbench.yml
Confirmed at commit `e9c112d409a907806abcd63ac783bb13ddff3024`, run **50562965800**:
- Ubuntu: **7 passed** focused workbench tests and **47 passed** existing journal/analytics/replay tests; Python compile, browser JS `node --check`, and preexisting standalone synthetic replay example all passed.
- Windows: **36 passed** focused workbench/journal/analytics tests.
- CI initially failed due absent PR45 replay files in PR61 and Windows tzdata; both repaired. An overbroad test assertion matching “raw” inside “drawdown” was corrected. No test failure was concealed.
- Subsequent commits extend stop/review UI, response sanitization, serialized projection and regression; **reverify their exact final SHA before claiming accepted**. No live or real-broker data testing, no full browser end-to-end test and no Windows manual desktop walkthrough are claimed.

Illustrative executed oracle: long/short 3-contract FIFO, 2 entry lots and 2 partial exits, gross USD **42** and net **36** with explicitly supplied fee amounts. Unknown-fee partial remains unknown-net; simulated actual and replay categories remain separated. The synthetic sample does not demonstrate profitable strategy outcomes.

## Known limitations / open gates
1. D01–D03 and D05 have working *independent* component evidence but not full unified app integration/acceptance; original UTC4h compatibility, recoverability and full D05 audit findings need independent review.
2. This MVP3 UI is local loopback-only but user notes and manually supplied actual records are unencrypted SQLite. Owner privacy/retention, local backups, recovery, permissions, deletion/export policies and threat-model review are required before production with actual trade history.
3. Generic CSV requires explicit mapping of one trade at a time; no sanctioned TopstepX account/export adapter until authorized sanitized example; no multi-account aggregation or provider-side reconciliation.
4. Journal frontend does not offer rich screenshots/attachments, account linkage or chart annotated candle replay; underlying storage supports local path references only. The UI's practice record is simulated, never a broker fill.
5. Historical session recording is **synthetic**; real market recording remains disabled. No chart/browser visual acceptance, chart rendering, real-time feed, orders, production deployment or broker connection.
6. D04 Trading Coach is deliberately deferred; D06 independently audit exact integration and 24 original findings, D07 requires explicit owner approval and controlled release.

## Resume instructions
1. Fetch PR64 latest head; review modified-file list and exact ancestry; verify no parallel agent changed the same files.
2. Query GitHub Actions workflow results and logs **at that exact head**, rerun narrowed jobs only if necessary.
3. Test terminal launch with `--demo`, navigate the localhost dashboard; run manual entry → partial exit → net P&L → analytics, as well as blind replay and invalid-data behavior.
4. Audit access/privacy, add backup/import policies where authorized, and capture D05 integration verification in evidence.
5. Share evidence with coordinator and independent D06/D07 reviewer. Keep PR64 **draft and unmerged**. Stop at genuine privacy/release approval gates only.

This document is a repository-persisted component handoff; it does not close the Master Completion Checklist entries or assert overall release readiness.
