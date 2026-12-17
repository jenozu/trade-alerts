# A07 — Combined Live-First MVP1 integration

Branch `integration/live-first-mvp1-combined`. Synthetic and mocked data only.
No live provider access, credential changes, market-data recording, chart
mutation, account operations, orders or legacy VPS activation were performed.
B01, B06, P05 and MVP2 functionality is not implemented here.

## Component ancestry

| Input | Exact accepted checkpoint | How included |
|---|---|---|
| PR37 core MVP | `6c89036d588ed687855ccd410a5e486c4ebafdb4` | ancestor of PR40 (start point) |
| PR38 independent chart levels | `12f9a183d0bd6485d4fa9e69c7acc7e9343a533d` | ancestor of PR40 (start point) |
| PR40 contextual runtime | `9e12f920178d48b329b2da3c0483513862dca47d` | branch start point |
| PR39 SNR remediation (A05) | `0afd8abf5f3821d9bc30188ded3216f6a2590318` | merge `c45fe82` (base PR37) |
| PR42 A06 security | `72fb28978a290a6a6e00ddf96680ca694eb92473` | merge `55c48f7` (base main `8f9b221`) |

Each checkpoint was verified to exist and to equal the live head of its PR at
integration time; no newer commit was substituted. Verify with:

```
git merge-base --is-ancestor <sha> integration/live-first-mvp1-combined
```

Topstep checkpoints (P03 `f5f2e57`, P04 `1976ca0`, PR3 `05bb8e4`) are
references only; nothing from topstep is merged into trade-alerts.

## Conflict resolution

Only `src/live_first_runtime.py` conflicted (PR39 vs PR40, three hunks).
`scripts/check_dashboard_workspace_browser.py` was changed by both and merged
automatically. PR42 merged without conflicts.

1. **Retained-snapshot fast path.** PR40 keeps a retained snapshot without
   renewing its publication lease or provider deadline. PR39 recomputed seeded
   readings at minute boundaries but also renewed `provider_expires_utc` on
   the retained envelope. Resolution: PR40's guard is kept in full, and PR39's
   seeded minute rule (`actual = max(cutoff, now)` in live mode) is added as
   an extra condition. This can only cause more recomputation. PR39's deadline
   renewal is **not** carried over, because it conflicts with PR40, with the P04
   requirement that identical replays never extend expiry, and with the A07
   restriction against inventing renewed deadlines.
2. **Analysis path.** Non-diagnostic analysis uses PR39 `runtime_snr` (same
   contract seed, conservative observed-only fallback, strict historical gaps).
   PR40's diagnostic-only NO ANALYSIS path is unchanged and never consults the seed.
3. **Display.** `readiness()` receives PR39's SNR input frames, which include the seed,
   so warmup counts are correct. It also receives PR40's contextual
   observation feed. `snr_seed_quality` (only when seeded) and
   `contextual_levels` are both published beside the bundle, never inside it.
   Contextual levels are computed from the exact observed prefix only.

Targeted tests: `tests/test_a07_combined_runtime.py`. Two mutation checks were
run. Restoring PR39's renewal fails two tests. Dropping the seeded minute rule
fails one test.

## Security preservation (A06)

- **20-file inventory.** All 20 files match PR42 exactly, with one exception: five
  `verify-*` workflows also install `requirements-live-integration.txt`, which
  PR37 added. PR42's pins, `contents: read` and `persist-credentials: false`
  are unchanged.
- **Legacy VPS workflow.** `run-trade-experiment.yml` is the exact quarantine blob
  `380ef46d626e131233794e4c02a27ac4f20bd6e5` from merge `55c48f7` onward.
  The unsafe original `d446fba…` is absent from the branch tip, but it remains
  in inherited history: the PR40 start point and merge `c45fe82`, just like the
  already-published PR37–40 heads. No history was rewritten, as A06 forbids
  rewriting. Hosted workflows run against the pushed head only. Workflow ID
  377647661 administrative state is recorded in the PR.
- **Inherited workflows.** The previous agent's finding was independently
  confirmed: 10 workflows had 43 mutable action refs and 16 checkouts that
  persisted credentials. All are now pinned to commit SHAs, using PR42's pins
  plus `setup-node` `49933ea…` (v4) and `upload-artifact` `ea165f8…` (v4).
  All 34 checkouts set `persist-credentials: false`. The
  `verify-trading-coach` overlay previously ran a credentialed
  `git fetch origin <sha>`. It now uses pinned, non-persisting checkouts of the same
  commits.
- **Regression guard.** `tests/test_a07_workflow_security.py` runs in
  `a06-security.yml` and checks every workflow for:
  - immutable pins and non-persisting checkouts
  - `permissions: contents: read`
  - no secrets, no `pull_request_target`/`workflow_run`, no SSH/remote copy,
    and no git network commands
  - the VPS workflow being the quarantine blob
- **Unchanged PR42 protections.** Logging and error redaction, archive screening,
  `.gitignore` exclusions and the security tests are unchanged from PR42.

- **Stale CI overlay.** In `verify-trading-coach.yml`, the overlay from the
  pinned commit `6b31366` (already an ancestor of this branch) no longer
  copies `tests/test_market_replay.py`. Accepted PR39 (`dfacd68`) aligned that
  test's 4h fixture to the CME session; its assertions are unchanged. The pinned
  copy reintroduced a UTC-aligned 4h bar, which the A05 contract correctly
  rejects. Hosted CI at `e26dcfb` failed on exactly this. The other overlaid
  files are byte-identical to the tree.

## P04 / B06 compatibility findings (assessment only)

On the combined checkpoint:

- **Provider expiry is exposed.** `GET /api/state` returns the original
  `provider_expires_utc` in live mode. It is never renewed on a retained
  snapshot, which is enforced by tests. In synthetic and mock modes it is `null`.
- **Completed-candle expiry is derivable.** A consumer can compute it from
  `snapshot.last_completed_candle.close_utc` and
  `snapshot.feed.max_completed_age_seconds`.
- **Gap: absolute server lease.** `Publication` enforces a 20 s lease with
  an in-process monotonic clock. Neither the lease deadline nor a wall-clock
  publication time is exposed, so P04 cannot compute its "earliest of"
  effective expiry. Required correction: record a wall-clock
  `published_at_utc` when a validated bundle is set, and expose
  `lease_expires_utc = published_at_utc + lease`. Compute it once, and never
  renew it on `updating` or a retained snapshot.
- **Gap: response metadata.** There is no response `at`/`expiresAt`, publication
  sequence or revision. Required correction: add a monotone publication sequence and a
  per-response timestamp, with expiry equal to the minimum of the original bounds.
- **Gap: provenance.** Publications carry identity fields and a digest but no
  authentication. A digest does not establish provenance. Required correction
  (B06): agree a transport and trust boundary, for example an owner-initiated export
  with an authenticated producer.
- **Not changed here.** None of this was implemented in A07. No transport,
  synchronization or chart activation was added.

## Remaining limitations

- Hosted CI runs Linux and Windows on synthetic data. No live, provider or
  desktop acceptance has been given.
- Windows hosts whose system Git config sets `core.autocrlf=true` fail four
  replay-provenance tests (`test_isolated_cache_replay.py`,
  `test_linked_derivation.py`). These tests create temporary repositories that
  inherit the setting. The failure also occurs at the untouched PR40 checkpoint.
  The tests pass with `GIT_CONFIG_NOSYSTEM=1`. This is an environment issue,
  not a code defect.
- `tests/test_automation_commands.py` skips one symlink case on Windows
  without symlink privilege. It runs in Linux CI.
- The dashboard has no lockfile (A06-FU01, SEC-012). This is deferred.
- The P04 gaps listed above remain open.

## Startup (synthetic) and rollback

```powershell
git worktree add ..\trade-alerts-a07 integration/live-first-mvp1-combined
cd ..\trade-alerts-a07
python -m pip install -r requirements.txt -r requirements-live-integration.txt
python -m dashboard.export_fixtures
cd dashboard; npm install; npm run build; cd ..
python -m src.live_first_app --mode synthetic   # http://127.0.0.1:8765
```

Or use `.\scripts\windows\Start-TradeAlerts.ps1 -Build -Mode synthetic`.

**Rollback.** Nothing is merged into `main`, so rollback means closing the draft PR and
deleting the branch or worktree. Accepted component branches are untouched. To return
to a component, check out its exact checkpoint above.

## Local verification (Windows 11, Python 3.12.10, Node 26.13.1)

All runs used the combined tree, before the documentation-only commit.

| Check | Result |
|---|---|
| Full Python regression (`GIT_CONFIG_NOSYSTEM=1`) | 1270 passed, 1 skipped (Windows symlink), 0 failed |
| Focused A06 security and workflow guard | 147 passed, 1 skipped |
| Combined runtime conflict tests | 6 passed; 2 mutation checks detected |
| Dashboard `tsc --noEmit` and `vite build` | pass |
| Dashboard Playwright fixtures | 14 passed |
| Actual backend and browser (`check_live_integration_browser.py`) | pass |
| Contextual loopback backend and browser | pass |
| Workspace backend and browser, plus restart | pass / pass |
| Practice backend and browser, plus restart | pass / pass |

These areas are covered within the full regression run:
- data contracts
- signed SNR and seed initialization
- contextual levels
- independent readiness
- atomic publication
- freshness, gaps and rollover
- storage and legacy UTC 4h replay
- journal, analytics and coach

Hosted CI results are recorded in the draft PR.
