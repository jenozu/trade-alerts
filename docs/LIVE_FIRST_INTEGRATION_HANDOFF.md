# Live First application integration — draft handoff
## Branch and source provenance
Dedicated feat/live-first-application-integration branch. See LIVE_FIRST_COMPONENTS.json for exact pinned heads and independent successful Actions runs. #24–27 each have merge base #23; #22 and #23 share main. Combined commit is a multi-parent commit on the new branch only. The single overlapping file phases.md retains both roadmap notice and contract status; no sibling ref changed. No recording-engine branch or open PR found. No existing PR merged.

## Windows local startup (PowerShell)
Requirements: Git, Python 3.12, Node.js 22 and npm. From a directory where you want the checkout:
```powershell
git clone https://github.com/jenozu/trade-alerts.git
cd trade-alerts
git switch --track origin/feat/live-first-application-integration
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-live-integration.txt
$env:PYTHONPATH = "$PWD;$PWD\src"
cd dashboard
npm install
npm run build
cd ..
.\.venv\Scripts\python.exe -m src.live_first_app
```
Open http://127.0.0.1:8765/ . Ctrl+C to stop. No credentials needed. Existing checkout: git fetch origin then git switch --track origin/feat/live-first-application-integration (or git switch if already local). No VPS. No separate frontend server required. Use --port if necessary. The runtime defaults to synthetic engine-generated session (30-second virtual steps). Mock mode: append --mode mock; uses actual ConnectionManager with in-process mocked REST and hub; no provider credentials or sockets. Fixture-only prototype remains available with npm run dev after python -m dashboard.export_fixtures, separate from integrated runtime. No fallback from live to synthetic.
 
Read-only live mode is experimental, **not certified**. Only after calendar and subscription review:
```powershell
.\.venv\Scripts\python.exe -m src.live_first_app --mode live --subscription sim --approved-gaps C:\path\approved-gaps.json
```
Use live instead of sim only for the verified data entitlement. Closure file contains exact UTC pairs [previous close,next open] for independently verified exchange holidays/maintenance over the warmup and runtime horizon. No default fabricated live calendar. Use existing private ProjectX env configuration per PR #27, never commit credentials. No provider data persistence, no export from integrated runtime, no trading endpoints.

## Wiring and safety
Single owner worker initializes source, reads detached view, gates on feed health/contract, processes completed prefixes, builds full UTC buckets matching legacy intraday resampler, calls signed SNR separately, and calls the original ContinuousAnalysis adapter. Provisional data is not completed confirmation. Six completed readings are required for actionable warmup. UTC fixed full buckets discard partial closure buckets; exact approved base gaps propagate to higher timeframes only when each omitted bucket overlaps a closure. This is a conservative integration convention, not validated chart parity. Synthetic gap schedule applies only to fixed synthetic dates; live uses reviewed explicit gap file. Engine publication clock hook records actual processing completion; no strategy change. Bundle uses original validated snapshot plus chart candles, descriptive signed alignment and separate provisional readings. Frontend polls atomic no-store /api/state once per second; bounded request timeout and server lease clear stale signals. Rejected input replaces latest publication with an explicit unavailable envelope (null snapshot), not a fabricated strategy state. HTTP polling chosen for simplicity, loopback and bounded failure; no WebSocket dependency. /api/health reports process state. Browser does not calculate trading signals. Existing 09:30 inclusive–10:30 exclusive entry window unchanged. Runs continuously at each completed minute, plus previews; no special strategy changes at 09:25 or 09:28. First startup warmup is one cumulative history; later new minutes processed in sequence, catch-up intermediate prefixes are nonactionable and no historical entries backdated. After feed failure, a new dataset generation drops prior scenario progression. Corrected REST prefixes halt manager and require explicit restart/re-warmup; no in-place rewrite. Rollover uses new engine/contract. The recorder protocol is optional; live and mock persistent recording refused. API retains latest in memory only, no JSON disk export or storage duplication.

## Outstanding decisions and limits
| Item | Disposition |
|---|---|
| Exchange calendar | Verified live holiday/early close schedule and future gap refresh needed; unknown gaps fail closed. No automatic calendar provider. |
| HTF chart boundaries | Superseded: 4h buckets are CME session aligned (shortened 14:00–17:00 ET final bar, DST aware); 1m–1h UTC buckets are identical to session buckets. See [LIVE_FIRST_SNR_REMEDIATION.md](LIVE_FIRST_SNR_REMEDIATION.md). Partial live buckets remain excluded. |
| Original SNR parity | Actual Pine output pending all six frames. SNR is descriptive only. |
| Strategy | Preserve legacy planner/state, risk/TP filtering, countertrend/CHoCH semantics; target-zone ranking and other unresolved decisions remain in #26. No new rules. |
| Recovery | Same-contract gap backfill uses new analysis dataset and no historical entry reconstruction. Historical corrections and capacity require explicit restart. No checkpoint recovery. |
| Schedule | Continuous per minute throughout feed, including premarket/post-open; no configurable 11:30 stop or 5-minute early schedule yet. |
| Feed thresholds | 15s provider trade receipt/source-event expiry, 90s completed age and 20s local publication lease are conservative provisional engineering defaults, not a latency certification. |
| Runtime performance | Full-prefix recomputation and engine's in-memory history may be costly; measure before adopting live. No incremental optimization, memory ceiling beyond feed store, or Windows certification. |
| Storage | Recorder seam only, permissions and separate storage implementation needed. |
| UI | Integrated export disabled; daily candle wire schema unsupported; no Topstep integration, order functionality or automatic delivery. |
| Dependencies | Direct FastAPI/uvicorn/httpx pins; existing Python dependency ranges and npm transitive lock unresolved. |
| Tests | Component runs verified separately; integrated workflow is authoritative for new results. Direct local clone blocked by DNS. No claim of Windows, live market, strategy correctness or end-to-end pass until observed. |

## Test evidence
```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_live_first_runtime.py
.\.venv\Scripts\python.exe -m pytest -q
```
Dedicated test-only workflow runs focused integration, full regression, fixture UI build/tests, and a browser check against actual local backend. Synthetic trace records actual scenario fields (which may be null/WAIT), time, six SNR values and per-update elapsed seconds, never forced READY/ENTRY VALID. Linux /usr/bin/time reports resource usage. No real data, remote deployment, historical profitability or order actions. Keep PR draft until tests and user review. 

### Initial combined test checkpoint
At ad43fd3425b6cbd6b40ad7bb33cafc5715e8e348, [CI run 49152016745](https://github.com/jenozu/trade-alerts/actions/runs/49152016745) reported 3 passed, 1 failed, 85.32 seconds (peak RSS 660012 KiB, 99% CPU across focused suite). Synthetic session failed at the next update after warmup; mock recovery, expiration/recording guard and initial API tests passed. Publication clock initialization was corrected so virtual market time is not compared against previous actual publication wall time. The demo warmup was reduced to a deterministic four-session sample sufficient for 15 completed four-hour candles; provider warmup unchanged. Re-run required. [Fixture dashboard run 49152016692](https://github.com/jenozu/trade-alerts/actions/runs/49152016692) passed TypeScript build and 10 browser tests at that checkpoint, not integrated browser validation.
