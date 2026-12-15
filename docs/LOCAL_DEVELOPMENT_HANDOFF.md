# Local development handoff: checkpoint 2026-12-14 ~21:30 ET (PR #36 published)

Read this first in a new session. It is the single resume point. Details are in:

- `docs/LIVE_ROLLOVER_STARTUP.md`: live rollover startup, warmup, closures and live-feed defects (audit notes)
- `docs/LOCAL_WINDOWS_INTEGRATION.md`: Windows integration, component SHAs, Windows fixes, scripts
- `docs/LIVE_FIRST_ROADMAP.md`, `docs/LIVE_FIRST_INTEGRATION_HANDOFF.md`, `docs/LIVE_FIRST_PROJECTX_HANDOFF.md`, `docs/LIVE_FIRST_SESSION_STORAGE_HANDOFF.md`, `docs/LIVE_FIRST_COMPONENTS.json`
- Specification: the trade-brain repo, `20-Architecture/LIVE_FIRST_SPEC.md`

## Published: draft PR #36 (2026-12-14)

**PR:** https://github.com/jenozu/trade-alerts/pull/36 (draft, not merged), base
`feat/live-first-application-integration` (PR #28), head `fix/live-first-windows-market-data-integration`.
Retarget to `main` once #28 merges. Nothing was merged. The local branch `local/integration-2026-12-14`
is preserved (never pushed); the publication branch lives in the worktree `..\trade-alerts-pub`.

**Exact ancestry of the publication branch** (`bd8106d` = PR #28 head, which pins #24 SNR `d28d295`,
#25 dashboard `aa70f8c`, #26 analysis `93843ab` and #27 ProjectX `e71ea49`):

| Publication commit | Local commit | Content |
|---|---|---|
| `7e367b2` | `1dbce1c` | Windows fixes, keep last bundle visible, chart scale, PowerShell scripts |
| `64738e8` | `3645b6c` | Partial quotes and batched trades |
| `c42fbce` | `6871ce6` | Feed thread, rollover start, warmup display |
| `3eda25e` | `f3b136f` | Handoff + observation script (local Windows user path replaced by `%USERPROFILE%`) |
| `d02a176` | `73bffcd` | Display state published beside the recorded bundle |
| `c552b86` | `7d1123c` | Count-only preview/REST diagnostics |
| `acd7c6c` | `5979cb4` | Boundary prints complete the closed-minute preview check |
| `f741a8a` | `e447458` | Stream-start minute excluded from the preview check |
| (this doc) | (this doc) | Handoff update |

The publication commits are cherry-picks of the local ones; only `3eda25e` differs (the path). The local
branch additionally contains the merges `989831d` (`origin/main` `ae3ef56`) and `8383680` (journal #30,
session storage #29), which are not in the PR.

**Why PR #28 and not #34 or `main`.** Every modified source file originates in #28/#27. `origin/main`
(`8f9b221`) does not contain #28, so a PR to `main` would duplicate ~3,300 lines of #28 and conflict
(modify/delete) on `main.tsx`, `style.css`, `live_first_runtime.py`. PR #34
(`feat/live-first-dashboard-features`) is #28 plus 53 commits of another agent's replay/coach/workspace
work; basing on it would make this PR depend on and carry that unrelated work. #28 is the smallest base
that contains every dependency, with no duplication.

**Integration with PR #34 (not resolved here; for the coordinating agent).** A dry-run merge of the
publication branch into `origin/feat/live-first-dashboard-features` (`027108f`, 2026-12-14) conflicts in
exactly two files; all other files, including `live_first_runtime.py`, `live_projectx.py`,
`contracts.ts` and `style.css`, auto-merge:
1. `dashboard/src/main.tsx`: the Chart price-range line (this PR drops far historical levels from the
   y-scale; #34 adds execution markers to the same expression) and the App nav/render line. Resolution:
   keep both: compute the range from the near levels as here, and include #34's execution markers.
   Also keep this PR's `display` merge in the `/api/state` poll.
2. `src/live_first_app.py`: this PR moves stream draining into a dedicated feed thread and gives the
   analysis loop detached views under a lock; #34 adds `workspace_directory`/`record_synthetic` arguments
   and a `recorder.observe()` call in the same worker loop. Resolution: keep the feed thread and lock
   unchanged, add #34's arguments, and keep `recorder.observe()` exactly once per analysis cycle in the
   analysis loop, never in the feed thread.

**Final privacy/security review (publication range `bd8106d..f741a8a`, plus this doc):** all diffs and
commit messages scanned. No `.env` value appears (checked by value; the only match is
`APP_TIMEZONE`, a timezone name), no tokens/JWTs/keys, no emails in content (commit author email is the
same one on ~400 existing public commits), no local user paths, no prices, no logs, databases,
Parquet/CSV, screenshots or PID files. The two `config/live_*.json` files hold a contract id, a start
time, CME halt windows and an aggregate volume-share note. Owner notes: `LIVE_ROLLOVER_STARTUP.md`
publishes derived aggregate ProjectX statistics (per-session volume share and minute counts, no prices);
`7e367b2` has author `Local Integration <local@localhost>`.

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
8. Display fields inside the published bundle broke the recorder protocol (#29 test); published beside it as `display` (`73bffcd`).
9. Preview/REST check false differences (`7d1123c`, `5979cb4`, `e447458`); see "Provisional candle investigation".

## Provisional candle investigation (2026-12-14, live sim, MNQH27, counts only)

| Run | preview checks | differences | notes |
|---|---|---|---|
| before (19:09 and 20:03 runs) | 7 / 15 | 7 / 14 | close differed in almost every minute |
| diagnostics only (`7d1123c`) | 10 | 9 | close 9, open/high/low 1 each; 115 of 116 late prints were previous-minute prints delivered after the boundary; adding them reproduced REST in 8 of 9 |
| after `5979cb4` | 15 | 1 | open only; tie-order 0 |
| after `e447458` | 13 | 0 | `preview_partial_minutes` = 2 with no reconnect (see limitations) |

Results: `data\reports\live-preview-check-2026-12-14-after-fix.json` and `...-e447458.json`.

**Cause.** REST bars were correct. (1) The final prints of each minute usually arrive a few hundred
milliseconds after the local minute turns over. They were dropped as late, so the sealed preview missed
them (mostly the close). (2) The minute in which the stream (re)starts is only partly observed (open missing).

**Fix and safety.** Prints of the previous minute arriving after the boundary are kept only in
`boundary_trades` and read only by the comparison counters in `reconcile`. They never enter the live
provisional candle, completed bars, `last_trade`/`last_event`, freshness, SNR, analysis or strategy
state. Prints for a minute that REST has already finalised are discarded. The partly observed minute is
not compared. Completed candles stay REST-authoritative, and a changed finalised bar still raises
`completed_prefix_changed`. No lookahead is possible: nothing published is rewritten, and the counters
are exposed only in `/api/health` diagnostics.

**Remaining documented limitations (no attempt to force agreement):** prints with the same exchange
timestamp have no documented sequence, so open/close ties may differ (counted as
`preview_tie_order_differences`, 0 observed). The live provisional candle of the current minute still
omits prints still in transit, and the first minute after a (re)connect is partial; both are display
previews only. `preview_partial_minutes` read 2 with one stream start (generation 1, 0 failures, no
reconnect): probably the same partial minute counted twice, once by a REST poll that ran before that
minute's bar was available and again by the next trade. Diagnostic count only (partial minutes are never
compared); not fixed, by instruction. A one-line fix is to remember the counted minute. About 40% of prints are exact duplicates by (time, price, size, type), so provisional
volume stays uncertified (`None`).

Source files modified on this branch:

- `src/live_projectx.py`, `src/live_first_app.py`, `src/live_first_runtime.py`
- `dashboard/src/{main.tsx,contracts.ts,style.css}`
- four `scripts/*` research lock-key fixes and `tests/test_research_archiver.py`
- `tests/test_live_projectx.py`, `tests/test_live_first_runtime.py`
- new: `scripts/windows/*.ps1` (Start, Stop, Test-TradeAlertsEnvironment, Test-ProjectXConnection), `config/live_*.json`, and the docs listed above

## Test results

- **Re-run on `f3b136f` (2026-12-14 19:15 ET):** full suite **1035 passed, 5 failed** (5 min 57 s;
  `data\reports\pytest-full-2026-12-14-f3b136f.txt`). Dashboard `npm run build` OK and Playwright
  **10 / 10 passed** (`data\reports\playwright-dashboard-2026-12-14-f3b136f.txt`).
  - 4 failures are environmental: `test_isolated_cache_replay.py` (3) and
    `test_linked_derivation.py::test_old_producer_code_verified_against_git_blob_after_checkout_changes`
    report "producer blob mismatch" because Git for Windows' *system* config sets
    `core.autocrlf=true`, which the tests' temporary repositories inherit. With
    `$env:GIT_CONFIG_NOSYSTEM="1"` both files pass (29 / 29). Not caused by this branch.
  - **1 real regression from `6871ce6`:** `test_session_storage_integration.py::test_orchestrator_recorder_protocol`
    (from #29, on `main`, not on the #28 base) asserts recorded bundle == published bundle. The
    display-only fields (`warmup`, `warmup_snr`, `analysis_gate`, `provider_feed`) are in the
    published bundle but filtered from recording. **Fixed (uncommitted working tree):** the
    runtime publishes them as `/api/state` `display` beside the bundle, the recorder receives the
    whole bundle again, the dashboard merges `display` client-side, and `live_observation.py`
    reads `display`. New test `test_display_state_is_published_beside_the_recorded_bundle`; the
    #29 test is unchanged.
- **After the display fix (2026-12-14, `GIT_CONFIG_NOSYSTEM=1`):** full suite **1041 passed, 0 failed**
  (5 min 28 s; `data\reports\pytest-full-2026-12-14-display-fix.txt`). Dashboard build OK and
  Playwright **10 / 10** (`data\reports\playwright-dashboard-2026-12-14-display-fix.txt`). Playwright
  uses fixtures, so the live `display` merge is checked only by type-check and the runtime test.
- Full suite (earlier, before the live-feed work): **1033 passed, 0 failed** on Windows.
- After `6871ce6`: 7 live-first suites (`test_live_projectx`, `test_projectx_client`,
  `test_live_first_runtime`, `test_live_contracts`, `test_signed_snr`, `test_session_storage`,
  `test_live_first_analysis`): **178 passed**. Saved to `data\reports\regression-live-first-2026-12-14.txt`.
- **Final (2026-12-14, `GIT_CONFIG_NOSYSTEM=1`):** local branch `e447458` **1044 passed, 0 failed**
  (`data\reports\pytest-full-2026-12-14-e447458.txt`); publication branch `f741a8a` **1002 passed, 0 failed**
  (`...-publication-f741a8a.txt`; fewer tests because #29/#30 are not on the #28 base). Publication
  dashboard build OK and Playwright **10 / 10** (`data\reports\playwright-dashboard-2026-12-14-publication.txt`;
  in a new worktree run `python -m dashboard.export_fixtures` first, the fixtures are gitignored).
- **15-minute sustained live observation (2026-12-14 20:03 ET, `73bffcd`):**
  `data\reports\live-observation-2026-12-14-2003.json`. 176 samples, 0 blank bundles, 0 feed failures,
  generation 1, provider feed `connected/fresh` in all 176, gate `warming_up` (4h 5/15) in all 176,
  16 completed minutes advanced, analysis median 555 ms / p95 703 ms / max 890 ms, `/api/state` median
  36 ms / max 284 ms, about 47% of one core, working set 131 to 135 MB, 13,565 quotes and 20,458 trades.
- **Backend-to-browser (20:02 ET):** WARMING UP banner (4h 5/15), provider feed card, NO ANALYSIS,
  five warmed SNR timeframes "context only", 4h WARMING UP 5/15, no console errors
  (`data\reports\browser-integration-2026-12-14-2002.txt`). The footer shows the engine-side gated feed
  reason during warmup, by design.
- Live counters at 19:09 ET (`data\reports\live-health-2026-12-14-1909.json`): 0 failures, 94 late,
  4,780 duplicates, preview 7 / 7 differences (see "Provisional candle investigation").
- Earlier measured: about 0.6 s analysis per update on about 1,440 bars (previously 13–17 s on 14 days of history).

## Running processes

The live app (sim subscription) was left running for the final preview check and is stopped at the end
of this session with `Stop-TradeAlerts.ps1`. To observe again, start the live app and run
`.\.venv\Scripts\python.exe scripts\live_observation.py 15` (counts and timings only, no prices).
`/api/health` `feed_diagnostics` exposes the preview counters.

- Logs: `data\logs\live-first-app.log` and `.err.log`. `data/` is gitignored and local only.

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

Immediate scope is now the core assistant only (live MNQ data, multi-timeframe SNR, structure and
liquidity levels, chart lines, preferred/alternative scenarios, entry/stop/target/invalidation
references). Do not start other features.

1. Coordinating agent: establish the combined #28 + #36 + #34 integration baseline and resolve the two
   documented conflicts (`main.tsx`, `live_first_app.py`) as described above.
2. Live reconnection test (only unit-tested), e.g. across the 17:00 ET halt; check
   `preview_partial_minutes` increments once per reconnect.
3. After Wed Dec 16 15:00 ET, verify that 4h becomes available, that analysis leaves NO ANALYSIS,
   and that structure, liquidity, scenarios and entry/stop/target/invalidation references populate.
   Check the engine's session-coverage gate.
4. Before Dec 24: review and approve a holiday closures file for Christmas and New Year.
5. Owner decisions pending: cross-contract continuity (rollover doc), live data entitlement and
   retention, Pine SNR parity references (meaningful only after ~60 bars per timeframe).
6. Windows test environment: 4 tests need `GIT_CONFIG_NOSYSTEM=1` because the Git for Windows system
   config sets `core.autocrlf=true`.
7. Known open items: 2.28 MB polling payload; the recorder is not wired to live mode (by design).
