# Dashboard Feature Integration — continuation handoff (PR #34)

**Status: implemented continuation; draft, final-head acceptance pending. Do not merge yet.** No strategy/SNR/confirmation changes, real provider recording, order APIs, external AI, remote deployment, branch rewrite or PR merge.

## Ownership and ancestry

Branch `feat/live-first-dashboard-features`, existing PR #34. Integration baseline `adc4c2fa7f0c5105ee5f1e1371d1f9e8b45be472` first parent main `8f9b2210eae8425be099f7934ee8c035093a2cf7`, additional parents pinned application, replay and coach. Resume checkpoint `794aa3c85fb0ec8c4bae6595dd9230353b730e29`. See LIVE_FIRST_DASHBOARD_FEATURE_DEPENDENCIES.json for exact component SHAs. PR32 remains 6b313660862ed99d1d276ccbcb70cb23a11ddc25. PR33 latest 01ff66e871d48acf9465d58d3010bcc540004bb1 is documentation-only relative to incorporated executable/test pin 3c0eb43c51e6cb533964e7ae40a5082c024fd6fc. No newer executable dependency needed. PR #28 includes #25. Master, coach/session review specification, repository rules and original assignment reviewed. Final branch SHA and exact CI runs are recorded in the PR description (a file cannot contain its own commit hash).

## Windows synthetic demonstration

From repository root in PowerShell; use existing Python 3.12 venv and Node 22.

    python -m pip install -r requirements.txt -r requirements-live-integration.txt
    python -m dashboard.export_fixtures
    Push-Location dashboard
    npm install
    npm run build
    Pop-Location
    python -m src.live_first_app --mode synthetic --workspace-directory "$env:LOCALAPPDATA\TradeBrain\synthetic-output\dashboard-demo" --workspace-demo

Open http://127.0.0.1:8765. Ctrl+C to stop. The live dashboard is the default; market engine is synthetic. Demo seeds a known synthetic session and manual replay-category journal example only. Never use the demo flag against real data. Reopen the same directory to recover journal and preferences; no reseed. Without a workspace directory historical features are unavailable while Live Trading stays functional. A private existing normal recording directory can be opened without the demo flag; real provider retention remains disabled.

Optional synthetic runtime recording (same app-owned database, no real provider data):

    python -m src.live_first_app --mode synthetic --workspace-directory "$env:LOCALAPPDATA\TradeBrain\synthetic-output\capture" --record-synthetic

Capture is explicitly enabled, runtime-produced reconstructed snapshots are labeled, publishes are authoritative SessionStorage transactions, a failure is sticky and visible, and observed loss of publication records a gap where storage remains available. Restart opens a new runtime dataset rather than fabricating continuity; prior immutable records remain. Graceful stop does not imply session ended. Do not run multiple writers.

### Isolated practice startup

Stop the normal app. Use a **different dedicated directory** (never the normal journal or capture directory).

    python -m src.live_first_app --practice-only --port 8766 --workspace-directory "$env:LOCALAPPDATA\TradeBrain\synthetic-output\practice-demo"

Open http://127.0.0.1:8766. This is a startup mode of the existing application and React bundle, not a new repository or strategy/simulator. Normal and isolated modes intentionally have different route registrations; a permanent DB purpose marker prevents opening a practice DB through the normal history API, and existing ordinary DBs cannot be adopted by practice. The practice mode currently seeds the built-in synthetic example, not arbitrary historical data imports. No ordinary journal, analytics, coach, fixtures, live state or arbitrary history routes are registered. The session picker returns only minimal metadata. All practice commands serialize on the same owner; active attempt identity and persistent checkpoints govern decisions. Starting a new attempt requires explicit finish of the current attempt, which locks new decisions and authorizes hindsight; switching older attempts cannot make them editable again. Guided/reveal exposure is irreversible for classification; repeated recordings remain repeated. Forward seeking beyond the attempt frontier is blocked until irreversible finish. Saved practice reviews are accessible only for the finished active attempt. Restart restores attempt cursor/decisions/assumptions, paused. No actual fills/orders. Independent means no assistant guidance exposed during that attempt, **not** proof the user has never seen the public fixture, other data copies, or future outcomes outside this process. This is an HTTP/application isolation boundary, not protection against a user reading their local SQLite or source files. No production blindness claim.

## Original assignment traceability

| Requirement | Implementation and limits |
|---|---|
| Seven workspaces; default Live | Existing React navigation/engine output preserved. Same chart and styling. |
| Journal and CSV | Category separation, ET entry/plan date window, direction/setup filters, pagination, detail, append-only plans/fills/notes/stops/corrections, explicit decision evidence, optimistic revision guard. Generic UTF-8 one-trade mapping, preview token bound to content/revision, duplicate detection/revalidation, confirmation. Actual metadata only from verified existing session/current source, disabled in demo. No assumed TopstepX schema. |
| Session Review | Knowledge-cutoff and exact market event sequence; chart, SNR, scenarios, structure, liquidity/FVG, timeline, quality, explicit fill-to-snapshot chart markers, associated notes/stops and backend whole-trade entry-cohort metrics. Only explicitly linked fills are marked; no inferred markers for unlinked executions. Market sequence and journal recorded-at cutoff are separate clocks. Subsequent evidence in separately confirmed hindsight pane. Last 100 events/240 bars/500 markers; earlier cutoff allows earlier inspection, not a full timeline virtualization. No fixed post-exit opportunity horizon or automatic session join. |
| Guided Replay | Existing MarketReplay, normal workspace synthetic-only and explicitly assisted; six frames, cursor, play/pause/step/reset/seek/speed; process-local single cursor. |
| Blind Practice | Dedicated isolated startup, same BlindPractice backend, independent/assisted/repeated labels, plan/market/limit/exit/partial/scale/stop/cancel/note controls, model assumptions, immutable attempts/restart, gap/ambiguity evidence, explicit hindsight and practice coach review. One flat-to-flat trade per attempt. No arbitrary recording import; demo-only and known fixture. |
| Analytics | Existing PerformanceAnalytics report and longitudinal engine, category/date/setup/direction/observation filters, gross/net/costs, outcomes, risk/R, equity/drawdown, execution/behaviour, excursions and missing coverage. No client FIFO or R computation. Rows capped for presentation; aggregates computed by engine. |
| Coach | Existing v1.1 deterministic individual/day/week/month reviews, evidence/uncertainty, goals and progress, saved immutable review revisions, next-session checklist and practice coach. Goal definitions append-only; no unsupported editing/deletion. Period review UI does not yet expose explicit market-session selection. AI disabled. |
| Settings | Persisted default chart timeframe, educational mode, guided replay speed; per-attempt simulation slippage/cap/fees persisted by simulator. Fixed Live default, ET chart/UTC knowledge presentation, no editable strategy or retention/AI switches. No external provider status beyond disabled. |
| API and resources | Typed commands, typed core journal/metrics/analytics/session/replay projections, opaque exact shared snapshots and some coach/engine dictionaries retained; validation, explicit categories/cutoffs, no-store, local loopback/trusted host, same-origin mutations, bounded POST lengths, two report slots, serialized practice, storage writer lock, report budgets (1,000 category trades/20,000 records, 20,000 session events, 5,000 index sessions). Oversized queries fail instead of silently truncating aggregates. Nested DTOs and true SQL-level pagination for every engine query remain incomplete. |
| Recording | Explicit synthetic-only app integration; actual provider retention disabled. No live performance guarantee or provider acceptance. |
| Verification | Focused/full, Windows, TypeScript/build, browser scripts and screenshots in dashboard workflow. New browser covers journal creation/CSV, event selection/hindsight, goals/reviews/preferences, isolated practice and restart. Final-head run required; see evidence below. |

## Verified evidence (not final-head evidence)

- Original 794aa3c workflow 49377478080: 101 focused, 65 Windows, Windows build passed; full 1082 passed/11 failed (Git fixture identity), browser skipped.
- Fix b04107fe735b08f5492fd2d7915b4d1512fb0c05, run 49380040712: Linux 101 focused (13 warnings), **1093 passed/1038 warnings, zero failures**, 10 frontend tests, production build and actual backend browser/restart passed; Windows 65 (13 warnings), build passed. Artifact dashboard-feature-integration-evidence ID 16802709067.
- Isolation checkpoint 9ae2d079f98f0d8d88e3333c525aba2dbcd9cb43, run 49380351176: Linux 103 focused (14 warnings), **1095 passed/1039 warnings, zero failures**, 10 frontend tests, production build and actual backend browser/restart passed; Windows 67 (14 warnings), build passed. Includes adversarial isolated practice API tests. Artifact ID 16802974503. The later practice browser UI was not yet in that checkpoint.
- The expanded continuation is committed after those runs. Do not interpret earlier green runs or screenshot artifacts as acceptance of newer code. The latest exact head, CI status and screenshot availability are recorded in PR #34. Direct clone remains blocked by DNS in agent environment; GitHub Actions is the actual execution environment. No tests removed or skipped to fix failures.

## Remaining limitations and acceptance gates

Do not merge until the exact final-head focused, full combined regression, Windows, TypeScript/build and actual browser workflows finish green and screenshot evidence is inspected. No latency guarantee: report threads and resource caps isolate request work from the live event-loop thread, but CPU/SQLite contention and disk growth at realistic scale are unmeasured. Source/recording capture remains synthetic-only; verified real provider retention rights and genuine sanitized TopstepX export remain separate decisions. The dedicated practice demo is not a general arbitrary-data blind dataset importer; no guarantee of unseen data across filesystem copies. No daily timeframe if absent from shared contract, no changed trade rules. No external AI integration or actual brokerage orders.

Run focused/full locally if desired:
    python -m pytest -q tests/test_dashboard_workspace.py tests/test_dashboard_practice.py
    python -m pytest -q
    Push-Location dashboard
    npm run build
    npx playwright install chromium
    npm test
    Pop-Location

Actual browser scripts (with the respective local servers and Python Playwright installed):
    python scripts/check_dashboard_workspace_browser.py
    python scripts/check_dashboard_practice_browser.py

The CI workflow captures the major workspaces plus CSV/hindsight/practice/coaching/restart screenshots in dashboard-feature-integration-evidence. Screenshots must be actual browser captures from the relevant run, not static mockups.
