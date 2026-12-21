# M01–M07 Unified Synthetic App — Integration Handoff

**Task:** M01–M07 unified modular application integration. **Status:** IMPLEMENTED / HOSTED SYNTHETIC CI PASS; owner Windows acceptance pending.

## Exact provenance

- Repository: `jenozu/trade-alerts` (public). Integration source: `modular` @ `833467c72df4e18a2379e64626e5e3a5be423906`.
- Integration branch: `integration/m01-m07-unified-20261219`; draft PR: [#68](https://github.com/jenozu/trade-alerts/pull/68) targeting `modular`. **No merge performed**.
- Accepted standalone source as recorded in `docs/verification/2026-12-19-windows-standalone.json`: PR65 M01–M04 @ `09765970370a9f1142deda5a44ab9b113edc19b1`; PR67 M05 @ `d9542c674ca8558f54ea7ebaac290185e5a7e7cf`; PR66 M06–M07 @ `00502a63f756e9d9db7e29b2969dc310c8c07d2b`. Original PRs/branches/history retained unchanged.
- **Last passing implementation checkpoint:** `ec71e4d0bc9c5d37e7d85c2e615284169ac640f3` (pushed).
- **Successful CI:** [GitHub Actions run 50572711030](https://github.com/jenozu/trade-alerts/actions/runs/50572711030), job `156048103076`, concluded SUCCESS on this exact SHA; browser screenshot artifact `unified-m01-m07-browser`, artifact ID `17344435651`, seven images.

## Deliverables and changed files

- 27 standalone source/workflow files copied unchanged into the integration branch from the three exact PR heads; existing individual launchers and tools remain functional.
- `unified/server.py`: one Python server, loopback binding, module-specific API routes; M01–M04 canonical calculations; M05 original monitor/fixture/six-timeframe SNR; M06/M07 original endpoints use a single shared `Workbench` and persistent local SQLite ledger.
- `unified/index.html`: seven accessible module tabs, per-module interactive UI, same-origin iframe mounting.
- `unified/scoping.py`: rewrites only legacy root-relative HTTP endpoints in served page bodies; no changes to standalone sources.
- `unified/browser_check.py`, `tests/test_unified_integration.py`, `.github/workflows/verify-unified-m01-m07.yml`: test suite, Chromium verification and screenshots.
- `SETUP-UNIFIED.bat`, `START-UNIFIED.bat`, `TEST-UNIFIED.bat`: one setup, one launcher, one PASS/FAIL test launcher.

## Executed verification — exact checkpoint

- Six unified HTTP integration tests: **6 passed**, including M01–M04 synthetic computation, M05 state and SNR, shared journal-to-analytics ledger, cross-origin denial and safety.
- Existing engines: **143 pytest passed**, plus **2 M05 unit tests passed**.
- Real Chromium browser: **7/7 tabs passed**, each module opened and interacted; screenshots saved to the Actions artifact.
- Defects found and fixed: missing delegated MVP3 HTTP handler methods; same-origin module iframe blocked by original frame-denial response; browser smoke assert attempted before explicit calculation. All resolved in passing run.
- **No local Windows execution has been claimed for the integrated application.** The owner-supplied seven standalone Windows results cover the individual modules only.

## Running from Windows repo checkout

1. Check out `integration/m01-m07-unified-20261219` (no main merge).
2. Double-click `SETUP-UNIFIED.bat` once to install an isolated Python environment (Python 3.11+, recommended 3.12).
3. Double-click `START-UNIFIED.bat`; use `http://127.0.0.1:8870` and all seven tabs. Leave launcher window open while using app; Ctrl+C stops the server.
4. Double-click `TEST-UNIFIED.bat` for local focused tests; PASS/FAIL displayed. The tests create an isolated temporary SQLite ledger and do not modify production data.

## Remaining limitations / acceptance gates

- Synthetic/manual practice only; **no market provider, live feed, broker/account endpoint, automatic trade placement or live activation**. Strategy R1–R4 entry qualification still withheld.
- M01–M04 demo inputs currently reuse synthetic test fixtures. M05 SNR consumes independent synthetic histories; not a shared real market clock.
- M06 and M07 share one ledger **in this unified app**; original standalone M06 and standalone M07 retain independent storage by design. Category separation (actual/replay/hypothetical) maintained; manual actual records require verified non-synthetic metadata.
- No Windows integrated app acceptance, Windows .bat execution, full privacy/backup/restore, comprehensive replay/partial exits, or release readiness certified by hosted Linux browser tests.
- Optional owner follow-up: Windows run of the three root `.bat` files and UI inspection. Do not import confidential journal CSVs until privacy and backup controls are independently reviewed.

## Handoff / resume

Next eligible assignment: owner Windows integrated smoke/acceptance and optional additional regression coverage, while preserving this passing checkpoint. Review PR68; do **not** merge into `modular` or `main` absent separate authorization. The GitHub Actions workflow is scoped to the isolated integration branch and PRs targeting `modular`. For failures, inspect exact CI run/job logs and implement fixes only on the isolated integration branch. No human approval was required to complete synthetic integration; approval remains required before promotion or live use.
