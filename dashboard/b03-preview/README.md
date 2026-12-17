# B03 / MVP1 — isolated scenario dashboard checkpoint

Source: Trade Brain PR9 @ 586ad6dd5730a0bbae87ed630dede97637c7ff1f; Trade Alerts PR47 @ 5b69c345cf61430fbf46536d3d132993b533323b; PR49 @ 2145f4443e00a0d5dce6ffbdc96d8cf81120fd9b. No changes to runtime, PremarketPanel, shared dashboard, dependencies or CI. Not integrated, no live use, no merge.

## Independent verification instructions (synthetic only)

From repository root, with its normal Python test dependencies installed (`python -m pip install -r requirements.txt`). The generator needs `PYTHONPATH` to include both the repository root and `src`.

PowerShell:
```powershell
$env:PYTHONPATH = "$PWD;$PWD\src"
python dashboard/b03-preview/generate_cases.py
```
POSIX shell:
```sh
PYTHONPATH="$PWD:$PWD/src" python dashboard/b03-preview/generate_cases.py
```
Then, in either shell (no lockfile is committed, so `npm ci` does not work):
```sh
cd dashboard
npm install --no-package-lock
npm run build
npx playwright install chromium
npx playwright test --config b03-preview/playwright.config.ts
```
For manual inspection run `npm run dev -- --port 4183 --strictPort`, then open http://127.0.0.1:4183/b03-preview/?case=full (or partial, historical, missing-window, disagreement, missing-producer, wrong-contract, mismatch, actionable, pending, failed). Fixtures are generated locally by the existing PR49 wiring function using the pinned PR47 synthetic test helper inputs and explicit PR49 sidecar shape. The harness is Vite development only; it is not an entry in the application build. No new test dependency. These fixtures model payloads, not actual provider or real-runtime browser acceptance. The generated JSON is ignored. The fixture generator and browser suite must be executed in a checkout with Python and dashboard dependencies; this connector-only authoring session cannot run them.

## Boundary

`PremarketScenarioReport({record})` accepts an unknown frozen B01 refresh envelope. Scope is explicit in result.report_scope / strategy_analysis, not inferred from completed_as_of. No current status, ranking, entry prices, stop/target instructions, plot/export/order action, live bundle, or callbacks. Validates envelope/report identity, history and exact contract before displaying; backend remains authoritative. Shows null vs empty selected structure where producer preserves it; The producer publishes no per-category "evaluated" marker, so a selected category with no entries is shown unavailable, not "none". A partial completion remains partial permanently. Unavailable source reasons remain visible. Use report data only; do not join /api/state.

## Coordinator integration gate

After corrected B02 is accepted, reconcile PR49 wiring and this child branch against exact approved B02 head. Add import/render in existing PremarketPanel using the frozen record (not latest runtime bundle), and pass the historical record for history review where authorized. Validate full/partial/pending/failed/rollover and expiration paths against actual synthetic HTTP endpoints; confirm current context and B06 publication authorization are separate. Run isolated tests, existing app regressions, hosted exact-head checks, and coordinator review. Do not merge or mark B03 accepted until verified. C01 D02/D04/D06–D14 and other unresolved policies remain withheld; PR9 source evidence fields that PR49 does not emit remain unavailable, not fabricated. The dashboard deliberately uses a scoped dark two-column layout matching the existing workspace, stacking on smaller screens, and a disclosure for provenance.
