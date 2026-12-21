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

Activation requires calling `MarketDataService.activate("ACTIVATE-PROJECTX-PRACTICE-READ-ONLY")` in code, or typing that phrase at the keyboard prompt of `START-UNIFIED.bat practice`. **No CLI flag, HTTP route or non-interactive run can activate it.** Credentials stay in `.env` (`PROJECTX_USERNAME`, `PROJECTX_API_KEY`) and need `requirements-live-projectx.txt`.

## Windows launchers
- `SETUP-UNIFIED.bat` (once)
- `START-UNIFIED.bat synthetic` — synthetic data, port 8870
- `START-UNIFIED.bat practice` — practice source with the owner authorization prompt, port 8880, own journal folder (pressing Enter at the prompt starts it prepared and not activated)
- `TEST-UNIFIED.bat` — Phase 2/3, launcher, unified, engine/adapter, journal and browser checks, PASS/FAIL

The earlier `START-PHASE2*.bat`, `START-PROJECTX-PRACTICE.bat` and `TEST-PHASE2.bat` were folded into these.

All launchers run `unified.launch`:
- The app takes exclusive ownership of its port, so two instances can never share one.
- If the port is taken, the launcher names what holds it (version, data source, process ID) and uses the next free port (up to 10). If the same journal is open elsewhere, it stops with instructions: one journal cannot have two writers. It never stops another program.
- If exactly this version, source and journal is already running, it opens that one.
- The browser opens only after this instance answers its own health check.
- The page header shows version, commit, `(modified)` if tracked files were edited, port and data source. An open page warns when its server stops or is replaced.
- `%USERPROFILE%\.trade-alerts\logs\launcher.log` records each start and stop reason, including "console window closed". A forced kill leaves no stop line.

## Testing actual practice data (owner step, not yet done)
1. Run `START-UNIFIED.bat practice` while MNQ is trading.
2. Read what it will do, then type the phrase it shows. Enter alone starts the app without connecting.
   It then offers the holiday closures (below). Enter skips them.
3. The window checks M01, M02 and M04 and prints PASS/FAIL per module. The report (no prices or credentials) is `%USERPROFILE%\.trade-alerts\logs\practice-check.json`.
4. Close the window or press Ctrl+C to disconnect. `START-UNIFIED.bat synthetic` is the synthetic fallback.

What the phrase authorizes: reading `PROJECTX_USERNAME`/`PROJECTX_API_KEY` from `.env`, logging in to ProjectX, downloading about 7 days of MNQ 1-minute history and streaming MNQ quotes and trades, until that window closes. Nothing else: the adapter's endpoint allow-list has no order or account endpoints.

Limits:
- "Practice" means ProjectX's simulated-data flag (`live=False`) for contracts and history. The login and the market stream use your normal ProjectX API account.
- It may displace another client on the same ProjectX market-data session; after three displacements this app stops trying.
- Holidays: only the two approved closures below are handled. Any other holiday or early close in the last 7 days makes
  M01/M02/M04 return `unclassified_history_gap` instead of guessing.

Found and fixed by offline rehearsal (`tests/test_practice_rehearsal.py`, real connection manager with a fake provider): the feed handled only about 4 events/s; scheduled halts and weekends marked the feed degraded, so M02/M04 were never fresh; a 3-day warmup lacked the previous session on Mondays and 4h SNR.

## Christmas and New Year closures

| Closure | No matching (ET) | UTC |
|---|---|---|
| Christmas | Thu 2026-12-24 13:15 to Sun 2026-12-27 18:00 | 12-24T18:15Z to 12-27T23:00Z |
| New Year | Thu 2026-12-31 17:00 to Sun 2027-01-03 18:00 | 12-31T22:00Z to 01-03T23:00Z |

Source: `src/cme_calendar.py` (B02, transcribed from owner-supplied CME exports). Third-party 2026 schedules agree. The CME web page
could not be read by the agent on 2026-12-21, so the owner checks it before approving.

- Approval: type `APPROVE-HOLIDAY-CLOSURES` at the second prompt. It applies to that window only, `live` scope, contract
  `CON.F.US.MNQ.H27` only, and expires 2027-01-11 23:00 UTC. No CLI flag, HTTP route or file grants it.
- A gap is accepted only if each of its scheduled minutes is inside an approved closure. A missing minute next to a closure, or any
  other gap, is still refused.
- No candles are invented. Higher-timeframe buckets cut short by the early close are left out.
- Shortened-session levels stay unavailable. On Mon 2026-12-28 the previous day (Dec 24) levels report
  `approved_closure_intersects_window`; M01 and M04 otherwise work.

## Account ID

Not required. The adapter logs in with `PROJECTX_USERNAME` and `PROJECTX_API_KEY` and never reads `PROJECTX_ACCOUNT_ID` or
`PROJECTX_CONTRACT_ID`; the contract is found by search. A changed practice account ID needs no edit.
