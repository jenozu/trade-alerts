# Dashboard Feature Integration — initial implementation checkpoint

**Draft; incomplete; do not merge or use for live trading acceptance.** This branch combines the exact component histories in LIVE_FIRST_DASHBOARD_FEATURE_DEPENDENCIES.json. First parent is main 8f9b2210eae8425be099f7934ee8c035093a2cf7, with #28, #32 and #33 pinned as additional parents. #25 is an ancestor of #28. Main's private-data gitignore additions are preserved. No existing PR merged or branch rewritten. Coach changes after the pin are not incorporated. Review specifications in trade-brain and component handoffs; no strategy, SNR, provider, contract or numerical engine changes.

## Windows synthetic demo (repository root, PowerShell)

    python -m pip install -r requirements.txt -r requirements-live-integration.txt
    python -m dashboard.export_fixtures
    Push-Location dashboard
    npm install
    npm run build
    Pop-Location
    python -m src.live_first_app --mode synthetic --workspace-directory "$env:LOCALAPPDATA\TradeBrain\synthetic-output\dashboard-demo" --workspace-demo

Open http://127.0.0.1:8765. Ctrl+C to stop. Use Python 3.12, Node 22 and an existing project venv. Use a dedicated demo directory; never pass the demo flag against a real journal. This seeds the same SessionStorage database using the existing replay example and adds one clearly labelled synthetic manual journal trade with two partial exits. Demo restart does not reseed. The live workspace is still the independent synthetic runtime engine, not the frozen recorded demo. No ProjectX credentials, provider recording, external AI or remote deployment. Normal startup with no workspace directory keeps historical features disabled; the live runtime remains unchanged. Existing private recording directories can be opened without the demo flag; no new provider data is persisted. Do not run multiple writers against the same DB.

## Integrated now

- Runtime navigation includes all seven requested destinations; static fixture UI remains compatible with original tests.
- Category-separated journal list, pagination, detail, manual trade plans, confirmed fill/stop/note/correction/decision-reference writes, immutable revision history and optimistic revision guards. Generic UTF-8 CSV (up to 1 MB) with explicit column mapping, preview, confirmation and revalidation, one trade at a time; preview tokens are process-local. Actual trades require exact verified recorded/current instrument metadata, are disabled in demo, and never accept a UI-supplied multiplier. Manual replay records are demo-only; simulator-owned records cannot be manually edited. No orders are submitted.
- Session inspection with UTC knowledge cutoff, recorded candle chart, six-timeframe SNR, scenario/level evidence and publication timeline. The timeline is a list, not a synchronized slider or trade-marker overlay. Actual personal executions are not joined automatically.
- Guided-only replay through MarketReplay, with server-side cursor, step/play/pause/reset/seek/speed/timeframe; no future analysis in a normal view. Explicitly assisted, no practice execution. No independent or blind claims.
- PerformanceAnalytics reports, date/setup/direction/observation filters, day/week/month grouping, financial metrics/coverage, realized net equity visualization, execution and behaviour evidence. No client FIFO/R calculation.
- TradingCoach deterministic trade and period reviews with evidence/uncertainty/history labels in nested views; no AI.
- Settings capability/status view, not an editable preferences store.

## Remaining blockers / scope deliberately withheld

- Journal date-window controls and real-provider metadata acceptance remain unverified. No guessed TopstepX mapping; generic mapped CSV only.
- BlindPractice requires server-wide visibility isolation, exposure history across review paths and restarts, explicit mode transition guards, attempt history and adversarial tests. The adapter rejects a blind mode field and does not expose attempt/order routes; do not certify actual blind integrity. Raw historical inspection is available only in this non-blind workspace. Guided replay is synthetic-only per engine. Replay state is one local shared guided cursor, lost on restart, not a multi-client session service.
- Session review: synchronized execution markers, personal session performance, explicit hindsight outcome pane, selected-event sequence for equal-time revisions, timeline scrubbing.
- Coaching: goal editing, saved review history, practice attempt adapter, next-session checklist dedicated UI, optional AI configuration remain absent. Period reviews currently omit selected market session context.
- Editable settings, provider retention approval and recording integration absent. Existing live runtime continues without recorder; historical demo is separately seeded, not live capture. Real provider retention remains disabled.
- Typed envelope/commands only, not fully field-typed nested DTOs; API reports are engine dictionaries. Response pages/last 240 candles/first 100 analytics rows are bounded, but underlying engine queries may materialize all selected data; performance at scale unverified. Sync endpoints run in FastAPI worker threads with two bounded report slots and same storage locks, not a guarantee of unaffected live latency. Guided commands serialized; no external AI or broker endpoint. No real data, account identifiers or secrets in CI. Not a security boundary against local users reading their own DB.

## Verification

    python -m pytest -q tests/test_dashboard_workspace.py
    python -m pytest -q
    cd dashboard
    npm run build
    npx playwright install chromium
    npm test

From root, with synthetic app running and Python Playwright installed:
    python scripts/check_dashboard_workspace_browser.py

CI workflow uses ubuntu-22.04 and windows-2022; existing integration runner is corrected from unsupported ubuntu-latest without relaxing tests. Inherited full-regression workflows now install integration requirements because combined test collection includes FastAPI. Initial checkpoint bd5c4d2 Windows job 151962313568 passed 64 tests (2 warnings) and TypeScript build; initial Linux focused step passed. Three inherited workflows failed collection for missing FastAPI before dependency fix. Neither those initial passes nor pending final-head workflows certify journal writes or the combined branch. The real-backend browser script captures Live Trading, Journal, Detail, Session Review, guided Replay, Analytics, Coach and Settings; restart check uses the same directory. Screenshot artifacts are actual browser output only if CI succeeds. No local clone possible due DNS, no test or build pass claimed before observed final-head evidence. See the draft PR for CI results and outstanding limitations.
