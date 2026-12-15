# Local development handoff: checkpoint 2026-12-14 ~19:15 ET

Read this first in a new session. It is the single resume point. Details are in:

- `docs/LIVE_ROLLOVER_STARTUP.md`: live rollover startup, warmup, closures and live-feed defects (audit notes)
- `docs/LOCAL_WINDOWS_INTEGRATION.md`: Windows integration, component SHAs, Windows fixes, scripts
- `docs/LIVE_FIRST_ROADMAP.md`, `docs/LIVE_FIRST_INTEGRATION_HANDOFF.md`, `docs/LIVE_FIRST_PROJECTX_HANDOFF.md`, `docs/LIVE_FIRST_SESSION_STORAGE_HANDOFF.md`, `docs/LIVE_FIRST_COMPONENTS.json`
- Specification: the trade-brain repo, `20-Architecture/LIVE_FIRST_SPEC.md`

## Objective and architecture

The MNQ "Live First v1.3" trading assistant: a **read-only** live analysis dashboard for
MNQ futures from ProjectX (TopstepX) market data. **It never places, modifies or cancels
orders, and it must never gain that ability** (owner requirement; Topstep account risk).

Data flows like this:

`src/live_projectx.py` (REST allowlist: Auth/loginKey, Auth/validate, Contract/search,
History/retrieveBars; MarketHub quotes and trades; no UserHub)
→ `src/live_first_app.py` (FastAPI on 127.0.0.1:8765; live feed thread plus analysis loop)
→ `src/live_first_runtime.py` (Orchestrator: aggregate 1m into 6 timeframes, signed SNR, gate)
→ `src/live_first_analysis.py` (ContinuousAnalysis engine) → `/api/state`
→ `dashboard/` (React/Vite, polls every 1 s).

The other modes are `--mode synthetic` and `--mode mock`. `src/session_storage.py`
(SQLite recorder) exists but is not wired to live mode (provider recording is disabled by design).

## Repository

- Path: `%USERPROFILE%\Projects\Trading\trade-alerts` (remote `jenozu/trade-alerts`)
- Branch: **`local/integration-2026-12-14`**, local only, never pushed, no upstream
- Repo-local git config: `core.autocrlf=false`, `core.eol=lf` (needed for the byte-hash integrity tests on Windows)
- Commits on this branch, newest first:
  - checkpoint commit adding this file (see `git log -1`)
  - `6871ce6` Rollover-based live startup, live feed thread, warmup display
  - `3645b6c` Handle live MarketHub partial quotes and batched trades
  - `1dbce1c` Local Windows integration fixes plus start/stop/diagnostic scripts
  - `8383680` merge `origin/feat/live-first-trading-journal` (`9320da5`)
  - `989831d` merge `origin/main` (`ae3ef56`)
  - base: `origin/feat/live-first-application-integration` `bd8106d` (PR #28 draft, which combines
    #24 SNR `d28d295`, #25 dashboard `aa70f8c`, #26 analysis `93843ab` and #27 ProjectX `e71ea49`)
- Session storage `a073e8f` is included through the journal branch. The analytics branch has no
  commits of its own. There are no branches yet for replay, coach or TopstepX chart import.

## Toolchain and dependency versions

Python 3.12.10 (`.venv`), FastAPI 0.115.12, uvicorn 0.34.2, starlette 0.46.2, pydantic 2.14.4,
httpx 0.28.1, websocket-client 1.9.2, pandas 2.3.3, numpy 2.5.5, pyarrow 23.0.1, PyYAML 6.0.4,
tzdata 2026.6, pytest 9.2.0, Python playwright 1.51.0 (test-only, Chromium headless shell),
SQLite 3.49.1. Node v26.13.1, npm 11.20.0, React 18.3.1, Vite 6.3.6, TypeScript 5.7.3,
@playwright/test 1.51.1. Git 2.56.0.windows.4. The dashboard lockfile is gitignored, so use
`npm install`, not `npm ci`.

## Live ProjectX status (verified 2026-12-14)

- `.env` (gitignored) holds the username and API key. **Never print or commit them.**
- REST read-only checks: login, contract, bars and freshness all PASS
  (`scripts\windows\Test-ProjectXConnection.ps1 -RestOnly`).
- MarketHub (sim subscription): PASS after the partial-quote and batched-trade fixes. Quotes
  and trades are received with 0 failures.
- Active contract: **`CON.F.US.MNQ.H27` (MNQH7)**. December Z26 expires Fri 2026-12-18.

## Rollover and closure configuration

- `config/live_rollover_start.MNQH27.json`: history starts at `2026-12-13T23:00:00Z`
  (Sun 18:00 ET), the first session in which H27 volume exceeded Z26 (54.2% against 1.2% in the
  prior session). `feed_minimum_bars` is 15. The record is refused for any other contract.
- `config/live_approved_closures.2026-12-14_to_2026-12-23.json`: only the CME daily halts and the
  Dec 18–20 weekend. It was checked against the CME holiday calendar. **It stops before Thursday
  Dec 24, which has an early close; a new reviewed file is needed for Christmas and New Year.**
- The 1,060 pre-roll missing minutes were NOT approved (they are outside the window).
  No cross-contract prices are used.

## SNR warmup status

Each timeframe needs 15 completed bars (Wilder ATR seeded on 14 TRs, plus `close[14]`).
At 19:10 ET Dec 14, 1m, 5m, 15m, 30m and 1h were available; 4h was warming up with 5 of 15 bars.
The 4h reading is expected after the 16:00–20:00 UTC bucket on **Wed 2026-12-16 (3:00 PM ET)**, if no
unexplained gaps occur. Until then the setup stays NO ANALYSIS; this is intended. Pine parity is
only meaningful after about 60 bars per timeframe (RMA seed decay); see the rollover doc.

## Bugs found and fixed (all sessions)

1. Blank dashboard during recalculation: the last bundle now stays visible as "updating" (`1dbce1c`).
2. Chart price scale crushed by historical levels (`1dbce1c`).
3. Windows: backslash lock keys, CRLF hashes, `write_text` newline, and monotonic tick `>=` (`1dbce1c`).
4. Live partial quotes caused a KeyError and endless reconnects (`3645b6c`), with per-field quote times in `6871ce6`.
5. Live batched trades caused `invalid_event_shape` (`3645b6c`).
6. The app read one stream event per second, so trades went permanently stale; fixed with a feed thread (`6871ce6`).
7. Warmup was shown as "disconnected" and hid valid SNR readings; the warmup gate display was added (`6871ce6`).

Source files modified on this branch:

- `src/live_projectx.py`, `src/live_first_app.py`, `src/live_first_runtime.py`
- `dashboard/src/{main.tsx,contracts.ts,style.css}`
- four `scripts/*` research lock-key fixes and `tests/test_research_archiver.py`
- `tests/test_live_projectx.py`, `tests/test_live_first_runtime.py`
- new: `scripts/windows/*.ps1` (Start, Stop, Test-TradeAlertsEnvironment, Test-ProjectXConnection), `config/live_*.json`, and the docs listed above

## Test results

- Full suite (earlier, before the live-feed work): **1033 passed, 0 failed** on Windows.
- After `6871ce6`: 7 live-first suites (`test_live_projectx`, `test_projectx_client`,
  `test_live_first_runtime`, `test_live_contracts`, `test_signed_snr`, `test_session_storage`,
  `test_live_first_analysis`): **178 passed**. Saved to `data\reports\regression-live-first-2026-12-14.txt`.
- **Pending:** the full suite has not been re-run since `3645b6c` and `6871ce6`. Dashboard Playwright
  tests have not been re-run since the UI change. The dashboard builds and type-checks.
- **Not completed:** the 15-minute sustained live observation was cut off when the Claude app closed, and no result was saved. Re-run it (next task 1).
- Live counters at 19:09 ET (`data\reports\live-health-2026-12-14-1909.json`, counts only):
  - 0 failures, generation 1
  - 5,836 quotes and 11,357 trades
  - 94 late and 4,780 duplicate trades
  - preview_checks 7, **preview_differences 7**: provisional and REST final bars differed every time. **Investigate this.**
- Earlier measured: about 0.6 s analysis per update on about 1,440 bars (previously 13–17 s on 14 days of history).

## Running processes

None. The live app and the observation script stopped when the Claude app closed (checked at the checkpoint).
The stale PID file data\state\live-first-app.pid may remain; the Start script handles that. To observe again, start the
live app and run `.\.venv\Scripts\python.exe scripts\live_observation.py 15` (counts and timings only, no prices).

- Logs: `data\logs\live-first-app.log` and `.err.log`. Screenshots: `data\reports\dashboard-*.png`.
  `data/` is gitignored: local only, and it holds no credentials or market data beyond logs.

## Commands

```powershell
.\scripts\windows\Test-TradeAlertsEnvironment.ps1
.\scripts\windows\Start-TradeAlerts.ps1 -Mode live -Subscription sim -ApprovedGaps config\live_approved_closures.2026-12-14_to_2026-12-23.json -RolloverStart config\live_rollover_start.MNQH27.json
.\scripts\windows\Stop-TradeAlerts.ps1
.\scripts\windows\Test-ProjectXConnection.ps1          # read-only connectivity check
```

The dashboard is at http://127.0.0.1:8765/. If a script is blocked, run
`Set-ExecutionPolicy -Scope Process Bypass` first.

To run the tests (PowerShell, from the repo):

```powershell
$env:PYTHONPATH="$PWD;$PWD\src"; .\.venv\Scripts\python.exe -m pytest -q
```

## Restrictions and permissions (owner instructions; still in force)

- Never place, modify or cancel orders. Never add order, position, account or UserHub
  capability, and never offer it as an option.
- No pushing, merging or remote deployment without coordinated approval. Do not modify other
  agents' remote branches.
- Never print, expose or commit credentials or tokens; `.env` stays gitignored.
  The assistant must not type API keys itself.
- Do not persist real provider market data. Do not run historical profitability experiments.
- Do not change the approved strategy rules. Do not weaken validation or tests.
- Do not fabricate candles or prices. Do not approve unexplained gaps. Do not combine
  contracts without approval.
- Authorized: local edits, PowerShell, dependency installs, local branches, tests, launching the app,
  and fixing integration problems.

## Exact next tasks

1. Retrieve the sustained observation result (path above), or re-run a 15-minute read-only
   observation that records CPU, memory, API latency, quote and trade counts and connection
   failures.
2. Re-run the full pytest suite and the dashboard Playwright tests on `6871ce6`+.
3. Investigate `preview_differences == preview_checks` (live provisional OHLC against REST final
   bars). It may be caused by dropped late or duplicate trades, or by REST bar semantics.
4. Live reconnection test (it has only been unit-tested), e.g. across the 17:00 ET halt.
5. After Wed Dec 16 15:00 ET, verify that 4h becomes available, that analysis leaves NO ANALYSIS,
   and that structure, liquidity and scenarios populate. Check the engine's session-coverage gate.
6. Before Dec 24: review and approve a holiday closures file for Christmas and New Year.
7. Owner decisions pending: cross-contract continuity (rollover doc), whether to push the fixes
   to component branches, live data entitlement and retention, and Pine SNR parity references.
8. Known open items: 2.28 MB polling payload; the recorder is not wired; the journal has no UI;
   replay, analytics, coach and TopstepX import are awaiting development.
