# Phase 2 — Shared read-only market data (M01/M02/M04)

## What changed
- `unified/market_data.py`: one `MarketDataService` owns market inputs for M01 (six-timeframe signed SNR), M02 (session levels) and M04 (M02 drawings). Consumers get detached deep copies. No order code paths.
- `unified/server.py`: demo calculations (`null` body) for M01/M02/M04 route through the service; explicit JSON input is unchanged. New `GET /api/market-data/status`; `/api/health` reports the source. New `--source {synthetic,projectx-practice}` (default `synthetic`).
- M03, M05, M06, M07 unchanged.

## Sources
| Source | Behaviour |
|---|---|
| `synthetic` (default) | Exactly the accepted standalone fixtures; results byte-identical to `standalone.tools.calculate` (tested). |
| `projectx-practice` | Prepared, **not activated**. Provider is never constructed or contacted. Demo calculations return HTTP 503 `prepared_not_activated`. |

## ProjectX practice path (reused, not rewritten)
On activation the service builds `src.live_projectx.local_manager(live=False, ...)` — the existing read-only adapter (endpoint allow-list: login, validate, contract search, history; market hub quotes/trades). Its `view()` is mapped by `inputs_from_view`:
- 1m completed bars → `src.live_first_runtime.aggregate` → six timeframes → optional same-contract seed via `seed_inputs` → `build_multitimeframe_signed_snr` (M01).
- Same 1m bars + provider feed health → `calculate_chart_levels` (M02/M04).
- Gaps are approved only when they contain no regularly scheduled CME minute (daily halt/weekend); any other gap is refused (`unclassified_history_gap`).

Activation requires calling `MarketDataService.activate("ACTIVATE-PROJECTX-PRACTICE-READ-ONLY")` in code. **No launcher, CLI flag or HTTP route does this.** Wiring an activation control is a separate owner-authorized step. Credentials stay in `.env` (`PROJECTX_USERNAME`, `PROJECTX_API_KEY`) and need `requirements-live-projectx.txt`.

## Windows launchers
- `SETUP-UNIFIED.bat` (existing, once)
- `START-PHASE2.bat` — synthetic shared data, http://127.0.0.1:8870
- `START-PHASE2-PRACTICE-PREPARED.bat` — practice source prepared, not activated
- `TEST-PHASE2.bat` — Phase 2 + unified + engine/adapter tests, PASS/FAIL
Existing `START-UNIFIED.bat` / `TEST-UNIFIED.bat` still work unchanged.
