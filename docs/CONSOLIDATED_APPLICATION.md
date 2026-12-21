# Trade Alerts: one application, modules M01-M07

Read-only. No order, account or production interface exists in any mode.

| Module | What it shows |
|---|---|
| M01 | Signed SNR on six timeframes |
| M02 | Session windows and chart levels |
| M03 | Premarket context report |
| M04 | Chart drawings |
| M05 | Current context and setup confirmation (unavailable until the strategy decisions are made) |
| M06 | Trading journal: manual and CSV entry, replay and blind practice, audit history |
| M07 | Performance analytics |

## Windows

1. `SETUP-UNIFIED.bat` once. It reuses an existing `.venv`, and does not touch `.env`, journals or logs. `SETUP-UNIFIED.bat core` skips the test browser download.
2. `START-UNIFIED.bat` and press S (synthetic demo data) or P (ProjectX practice). `START-UNIFIED.bat synthetic` and `START-UNIFIED.bat practice` skip the question.
3. `TEST-UNIFIED.bat` ends with `PASS` or `FAIL`. `TEST-UNIFIED.bat full` adds the whole repository test suite (about 15 minutes).

Each script reports `PASS` or `FAIL` and exits non-zero on failure. Setting `UNIFIED_NO_PAUSE` removes the final pause; `UNIFIED_NO_BROWSER` stops the launcher opening a browser.

## Data

| What | Where |
|---|---|
| Synthetic journal | `%USERPROFILE%\.trade-alerts\unified` |
| Practice journal | `%USERPROFILE%\.trade-alerts\unified-practice` |
| Launcher log, practice check report | `%USERPROFILE%\.trade-alerts\logs` |
| ProjectX credentials | `.env` in this folder (never read unless you type the authorization phrase) |

The first start after upgrading from an earlier build backs up each journal database to `<data>/backups/` and adds the `practice` trade category. Close any older copy first; one journal can have only one writer.

## Practice data

Choosing P prints what will be read and asks you to type the authorization phrase. Pressing Enter starts the app without connecting. After activation the window runs the module checks and writes a report without prices or credentials to `%USERPROFILE%\.trade-alerts\logs\practice-check.json`.

See `docs/PHASE2_SHARED_MARKET_DATA.md` (shared data), `docs/PHASE3_M03_M05_SHARED_DATA.md` and `docs/MVP3_JOURNAL_ANALYTICS.md` (journal and analytics).
