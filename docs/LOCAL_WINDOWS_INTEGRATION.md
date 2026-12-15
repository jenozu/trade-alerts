# Local Windows integration record — 2026-12-14

Local-only branch `local/integration-2026-12-14` (no upstream, not pushed). Windows 11 Pro,
32 GB RAM, Python 3.12.10 venv, Node 26.13.1 / npm 11.20.0, Git 2.56.0.windows.4.
Synthetic and mocked provider only: ProjectX authentication not attempted (API key blank).

## Component SHAs combined
| Component | Ref | SHA |
|---|---|---|
| main (PR #22 docs, #23 data contracts merged) | origin/main | ae3ef564782647f7c48d3584c61086041074a205 |
| Application integration (#28 draft; pins #24–#27 below) | origin/feat/live-first-application-integration | bd8106d8f66fdf4e1c55dc86564662b2a88f9bbf |
| ├ #24 signed SNR | feat/live-first-signed-snr | d28d295b45630895d5b3ca3b5281794b0b343ae7 |
| ├ #25 dashboard | feat/live-first-dashboard | aa70f8c01763288714bfd725ed7f9b7067993802 |
| ├ #26 continuous analysis | feat/live-first-analysis-engine | 93843abc289332f9459093339adc43f315510aeb |
| └ #27 ProjectX market data | feat/live-first-projectx-market-data | e71ea49936058ebac80717f9f066ad11c04b0201 |
| Session storage | feat/live-first-session-storage | a073e8f (contained in journal) |
| Trading journal (on top of storage) | origin/feat/live-first-trading-journal | 9320da5 |
| Performance analytics | origin/feat/live-first-performance-analytics | 9320da5 — no own commits yet (awaiting development) |

Merges: integration ← origin/main (clean) ← trading-journal (clean). Market Replay, Trading
Coach and TopstepX chart import have no branches yet.

## Local fixes (root causes)
1. **Dashboard blank ~93 % of the time** — `Orchestrator.consume` replaced the publication with
   `calculating / bundle=None` for the whole recalculation (measured 13.5–17 s per update,
   full-prefix recompute of ~5,070 1m bars). Fix: `Publication.updating()` keeps the last
   validated bundle visible, labelled `updating`, **without extending its 20 s lease**; the
   dashboard shows an explicit UPDATING banner with the as-of time. Verified 0/45 blank samples.
2. **Chart unreadable** — price scale included every overlay (1,480 liquidity, 599 FVGs from all
   prior days), compressing candles to a sliver. Fix: scale to visible candles + entry/stop/target
   zones; draw only overlays intersecting the range, clipped; do not draw `invalidated` liquidity;
   caption states how many are not drawn (all remain listed).
3. **Lease test flaky on Windows** — `elapsed > lease` with lease 0 within one ~15.6 ms
   monotonic tick. Fix: `>=` (zero lease is expired on every OS).
4. **Research lock keys used backslashes on Windows** (`git show sha:scripts\x.py` rejected).
   Fix: `relative_to(...).as_posix()` in 4 scripts — byte-identical output on Linux.
5. **Test wrote CRLF on Windows** (`test_sha256_file_is_stable`) — write with `newline="\n"`.
6. **CRLF working tree** (global `core.autocrlf=true`) breaks byte-hash locks and archived
   artifacts. Remedy: repository-local `core.autocrlf=false`, `core.eol=lf` and LF re-checkout;
   tests' temporary repos via `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.autocrlf GIT_CONFIG_VALUE_0=false`.

No strategy, config or legacy engine file changed (component diff vs main touches only `.gitignore`).

## Test results (Windows)
- Full suite before fixes: 1020 passed, 13 failed. After code fixes, CRLF tree: 1027 passed, 6 failed
  (all `producer blob mismatch` / `artifact drift` from CRLF). Same 63 research tests in an LF checkout: 63 passed.
- Components: contracts 57, signed SNR 36, analysis 8, ProjectX adapter 17, projectx_client 26,
  market_state 7, production ops 17, session storage 21+1, trading journal 20, runtime 8 — all passed.
- Browser: fixture dashboard Playwright 10/10; integrated backend-to-React check passed.
- Synthetic recorder check: Orchestrator → SessionStorage, 3 snapshots/1,013 events, causal as-of
  queries, ledger UPDATE/DELETE rejected, verify after reopen.

## Daily use
```powershell
.\scripts\windows\Test-TradeAlertsEnvironment.ps1   # diagnostics, never prints secrets
.\scripts\windows\Start-TradeAlerts.ps1             # synthetic; -Mode mock; -Build to rebuild UI
.\scripts\windows\Stop-TradeAlerts.ps1
.\scripts\windows\Test-ProjectXConnection.ps1       # read-only REST + MarketHub; refuses blank key
```
Dashboard: http://127.0.0.1:8765/ (loopback only). Logs: `data\logs\live-first-app.err.log`.
Live mode needs `-Subscription sim|live` and a reviewed `-ApprovedGaps` closure file.

## Open items
- Engine latency 13.5–17 s per update (lease 20 s) — profile before live use (roadmap phase 10, #26 owner).
- `/api/state` payload 2.28 MB per 1 s poll (full liquidity/observation history in every snapshot).
- Session storage not wired into the app runtime (recorder seam only; provider recording refused by design).
- Journal has backend + CSV import, no dashboard UI; analytics/replay/coach awaiting development.
- Exchange calendar / approved closure gaps, SNR Pine parity, ProjectX entitlement and retention unverified.
- Dashboard `package-lock.json` is gitignored by design decision; npm transitive versions not locked.

## Live testing (2026-12-14)

ProjectX REST and MarketHub verified read-only. Live startup from the verified MNQ roll, warmup per timeframe, approved closures and the live-feed defects found are documented in [LIVE_ROLLOVER_STARTUP.md](LIVE_ROLLOVER_STARTUP.md).

