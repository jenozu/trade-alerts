# B02 — Independent SNR/context readiness, runtime responsiveness and CME calendar

Branch `feat/mvp1-b02-independent-readiness`, based on accepted B01
`43d30e93ed7c4ce343d507702d17c4b67d69317a`. Synthetic and mock verification only.
No provider access, market-data recording, account operations, chart mutation,
or production calendar activation.

## 1. Measured problem (before)

Windows, synthetic source, ~5,065 one-minute bars, B01 code, unprofiled:

| Stage (per runtime cycle) | ms |
|---|---:|
| Whole cycle (CPU ≈ wall; CPU-bound) | 16,070–18,330 |
| `ContinuousAnalysis.update` (full strategy) | 13,800–15,500 |
| …of which `legacy_features` | 10,500–12,200 (~68%) |
| Series validation / aggregation / signed SNR / contextual sidecar | ~600 / ~650 / ~430 / ~780 |

Confirmed bottlenecks:

1. The full legacy strategy reran on **every** cycle, including preview-only
   changes. Nothing new (SNR, context, refresh result) could publish until it
   finished.
2. Independent SNR and context (~2–2.5 s of work) were computed **after** the strategy.
3. `validate_candle` ran ~40,000 times per cycle for ~5,070 rows (8 identical
   series passes, each re-validating and JSON-copying the instrument per candle).
4. Hidden/background browser tabs throttle the dashboard's 1 s `setTimeout`
   polling to ~1/minute (Chromium intensive throttling). The server completed
   refreshes in 10–21 s, but the hidden page rendered them after ~60 s. This is
   a plausible cause of the "refresh timeout" seen in the browser.

Synthetic mode has no `feed_lock` contention (the feed thread exists only in
live mode); live lock contention remains unmeasured (C03).

## 2. Design (after)

### Context-first publication with same-cutoff revision

The snapshot contract already supported revisions (`revision`, `supersedes_id`,
same `as_of_utc`, validated by `validate_snapshot_sequence`). B02 uses it without
a schema change:

1. On a new completed bar (or when no full analysis is current, or when a manual
   refresh is pending), the runtime thread computes aggregation, signed SNR and
   the observed-only contextual sidecar and commits a **fresh canonical
   `NO ANALYSIS` snapshot** (revision 0) carrying the warning
   `Full strategy analysis pending: independent SNR/context only`. It publishes
   it atomically with its sidecar: status `context_ready_analysis_pending`,
   `display.analysis_stage = "context_first"`. All strategy fields are null, with
   no drawings, scenarios or setup.
2. A single background worker (`mnq-strategy`) runs the unchanged full strategy
   for the **identical** prefix, preview, cutoff and SNR inputs. It commits it as
   revision 1 (`supersedes_id` = the context-first id, same `as_of_utc`, higher
   `sequence`) with `analysis_stage = "full"`, status `ready`.
3. One writer lock serialises every engine commit and publication. Engine commits
   are token-guarded (`prepare()` / `commit()`), so a background result can never
   commit over a newer snapshot. A strategy result is **discarded** (never
   republished, never re-dated) when:
   - a newer snapshot was published (new bar);
   - the runtime blocked (stale feed, integrity failure, stop);
   - the epoch changed (contract/seed/restart);
   - in live mode, the original provider-receipt or completed-bar deadline passed
     while computing (`strategy_withheld_expired`).
4. Preview-only changes while the strategy is computing are deferred. The current
   envelope keeps its **original** lease: no renewal, and it expires on its own if
   the computation outlasts it (unchanged fail-closed behaviour). When idle, a
   preview-only change runs the full strategy directly, as before, without
   flipping the display back to partial.
5. Synthetic and mock clocks advance only while the strategy worker is idle, or
   when a manual refresh requests new evidence. In live trading, bars arrive slower
   than analysis.

`Orchestrator(background_strategy=False)` (the default, used by existing tests
and tools) is byte-for-byte the previous inline behaviour. The application enables
the background mode.

Unchanged: signed SNR formula `(Close − Close[14]) / ATR(14)`, Wilder ATR, strict
±1.25, exact MNQ identity, completed/provisional separation, observed-only context
(seed excluded), conservative seed validation, aggregation gap gate, original
provider expiry, no lease renewal, fail-closed stale/missing data, A06 controls.
Context-first snapshots never contain structural selections: "existing validated
significant structural levels" become available only with the full revision, and
are explicitly unavailable before it.

### Partial informational refresh reports (B01 integration)

Refresh completion is evaluated on every publication (`on_publish`). A report
completed by a context-first snapshot is labelled
`result.report_scope = "partial_independent_context"`,
`result.strategy_analysis = "pending"`, `result.setup_state = "NO ANALYSIS"`
(schema 1.2.0). The dashboard shows **PARTIAL REPORT · … not a completed
analysis**. `actionable` stays constant `false`. A later full revision does not
modify a completed report. A full revision whose parent is not the request
baseline is checked for stream continuity on its own fields.

### Measured validation optimisation

`validate_candle_series` memoises **successful** validations only, keyed by a
SHA-256 over the exact canonical bytes of every candle, the expected instrument,
timeframe, as-of and the legacy-4h read scope. The cache holds 16 entries and is
thread safe. Any changed byte, field, cutoff or scope is fully validated again.
Failures are never cached. The engine validates the series once and takes one
detached copy instead of per-candle copies (identical checks).

## 3. B06 producer interface (coordination)

Consumers of `/api/state` (dashboard today; any B06 transport later):

| Field | Meaning |
|---|---|
| `status` | `context_ready_analysis_pending` (new), `ready`, `updating`, `warming_up_or_degraded`, block reasons, `publication_expired` |
| `display.analysis_stage` | `context_first` or `full` (present in application/background mode) |
| `bundle.snapshot.revision` / `supersedes_id` | full result supersedes the context-first snapshot at the identical `as_of_utc` |
| `provider_expires_utc` | the ORIGINAL provider-receipt deadline of the observation; never extended by the revision |

Rules for B06:

- Chart drawings may derive only from `analysis_stage == "full"` and `status == "ready"`.
- A context-first envelope must never create, update or remove drawings.
- Treat each envelope atomically (bundle + sidecar). Never combine a context-first
  sidecar with an older full snapshot.
- Absolute server lease export, response sequence/provenance and authenticated
  transport remain B06 work (A07 limitation), unchanged here.

## 4. CME calendar (CAL01–CAL12)

`src/cme_calendar.py` transcribes the 24 owner-supplied export observations
(Trade Brain PR4 @ `96b2757f`) and parses them fail-closed. It derives no-matching
intervals only from explicit non-OPEN→OPEN transitions; blank or unreopened windows
authorise nothing. The derived intervals equal the four coordinator candidates
exactly (300 / 3165 / 4605 / 4380 min), plus the regular 60-minute maintenance
breaks.

The module also models:

- regular 1380-minute sessions;
- DST weekends (2026-11-01, 2027-03-14);
- separate exchange-trade-date and strategy-session dates;
- holiday-clipped buckets (`min(nominal end, segment end)`, complete only after the
  effective close with every expected observed minute; no fabricated OHLCV).

Permissions go through `ReviewedCalendar`. **Shipped disabled with zero
approvals.** An approval is bound to an exact contract, a single scope
(`historical_seed` or `live`, separate) and an expiry. It grants nothing if any
interval is unsupported by evidence, if a future schedule (Christmas/New Year) is
not revalidated, or if an omission allowance or the A05 ATR-only exception is
enabled. The runtime aggregation path does not consult this module, and the
accepted A05 config files are unchanged. `tests/test_b02_cme_calendar.py` holds
26 synthetic tests covering CAL01–CAL12.

**Owner decisions required before any activation:** approve or reject each
candidate interval per purpose and exact contract (A05 D1); revalidate the
Christmas/New Year schedules; review integrating holiday-clipped candles into
the runtime aggregation and validators.

## 5. Results (after)

Synthetic source, Windows, ~5,065 bars, server-side latencies (authoritative; the
hidden browser pane throttles timers to ~1/min, so client timings there are not used).

| Metric | Before (B01 `43d30e93`) | After (B02) |
|---|---|---|
| Cold first bundle | 17.1 s | context-first ~3.7 s, then full rev1 |
| Independent SNR/context publication (p50 / p95) | only with full analysis, 16.1–18.3 s cycle | 1.67 s / 2.50 s (max 2.86 s, 33 samples) |
| Full strategy publication from cycle start (p50 / p95) | 16.1–18.3 s (inline) | 17.7–24.2 s / 22.7–31.7 s (background, under refresh load) |
| Manual refresh, back-to-back (p50 / p95) | 20.6 s / 21.2 s | — |
| Manual refresh, random arrival (p50 / p95), all | 13.2 s / 20.1 s | 3.0 s / 25.0 s |
| — partial_independent_context | n/a | 2.2 s / 3.4 s (16 of 30) |
| — full_analysis | 13.2 s / 20.1 s | 11.7 s / 25.5 s (14 of 30) |
| Refresh outcomes (final run) | 24/24 completed, 0 timeouts | 30/30 completed, 0 timeouts, 0 failures |
| Runtime outcome counts (final run) | — | 18 context-first, 16 strategy published, 12 superseded, 0 withheld-expired, 0 failed, 1 epoch |
| Validation (series) | 0.6–1.1 s, ~40k `validate_candle` calls | memoised on exact canonical bytes; context-first p50 3.44 s → 1.88 s (isolated) |

Full strategy latency is unchanged or slightly higher: the legacy strategy
(~10–12 s `legacy_features`) is untouched and now shares the GIL with
context-first cycles. B02 removes it from the critical path; it does not make it
faster (see section 6).

### Faults found by the after-benchmarks (fixed, with regression tests)
1. **Refresh starvation of the full strategy** — every pending refresh
   superseded the running worker. A refresh may now pre-empt a strategy run
   at most once; new completed bars still pre-empt.
2. **Superseded job blocked the runtime** — a job dequeued just before a newer
   context-first commit failed `prepare()` and forced a new epoch. It is now
   counted as superseded and discarded.
3. **Lease expiry cancelled valid strategy results** — the worker compared
   against the lease-gated read. The writer now compares stored snapshot ids;
   readers still enforce the lease and nothing is renewed.
4. **Refresh continuity rejected a revision baseline** — requests timed out as
   `session_or_contract_changed` when the baseline was itself a full revision.
5. **Dashboard showed fresh context as stale** under
   `context_ready_analysis_pending`; fixed without enabling setups/overlays.

### Verification
- Full suite on the B02 worktree: 1315 passed, 4 failed, 1 skipped (1320 = 1283 + 37
  B02 tests at that point). The 4 failures (`test_isolated_cache_replay` ×3,
  `test_linked_derivation` ×1, "Original producer blob mismatch") fail identically on
  the untouched B01 worktree: pre-existing Windows line-ending blob issues.
- After the fixes above: focused regressions 122 passed + B02 context-first 10 passed.
- Browser: `check_contextual_runtime_browser.py` and `check_live_integration_browser.py`
  pass; PARTIAL banner, partial refresh report and fresh context-only SNR verified.

## 6. Remaining bottlenecks and limitations

- The full legacy strategy still costs ~12–15 s per run (scorer, DOL registry,
  structure, liquidity registry, row-wise pandas). Incremental strategy
  computation remains C03.
- Context-first latency is ~1.7–2.0 s at ~5,000 bars, near the 2 s engineering
  target. It scales with history length (aggregation, signed SNR and independent
  windows still process the full prefix).
- The background strategy shares the GIL with the runtime thread. Context-first
  latency is measured with the worker idle and while it is busy.
- In synthetic mode the simulated clock pauses while the strategy runs. Live bar
  cadence is 60 s.
- If a strategy run exceeds the publication lease (20 s) without a new bar, the
  context-first envelope expires as before (fail closed; no renewal).
- Browser figures from a hidden Browser pane are throttled; server-side latency
  is the authoritative refresh measurement. The dashboard now re-polls
  immediately when the tab becomes visible again.


## 7. Independent B02 correction — B06 owner decisions supersede section 3

Correction branch `fix/b02-independent-runtime-review` from PR48 exact
`a8079838012f9390a58c854e969a1c6ded2aeb75`. No merge or actual transport/provider/chart use.

- D06: a fresh canonical context-first rev0 may be produced even when a signed
  SNR timeframe is unavailable; strategy fields remain null and setup NO ANALYSIS.
  Context sidecar and exact matching identity/cutoff must be independently valid.
  B06-A owns authentication and the narrow explicit Sync eligibility gate; there
  is no plot permit in the runtime or in historical/premarket reports.
- Original UTC server issued/expiry fields are exported beside the bundle;
  monotonic and UTC expiration are both enforced by Publication. Same-cutoff
  revisions inherit the original UTC deadline and original provider/completed
  deadlines. The per-contract in-memory watermark accepts only newer completed
  candle opens or preview receipts, not polling time, a disappearing preview,
  or a later provider deadline alone. Repeated observations cannot reissue
  expired or blocked publications. No transport protocol or nonce implementation.
- A superseded worker exception cannot invalidate a newer publication; a
  validated strategy-degraded revision cannot replace independent fresh rev0.
- Calendar remains disabled and unwired. Correct both sides of a split bucket
  and reject missing/future approval records; the approval date comparison is
  UTC date only, not an activation timestamp. Exact owner authorization required.
- Original SNR run 50017935558: attempt 1 job 154183704508 passed focused signed
  SNR, remediation and contract/legacy steps; full suite cancelled near 15-minute
  limit. Attempt 2 job 154194287689 failed after ~3 s, no steps; log returns
  BlobNotFound, no artifacts. Exact failure cause is not established.
  Journal 50017936053/storage 50017935844: Windows and pinned jobs passed,
  Linux regression test steps report success but job conclusions cancelled.
- Focused rational-number SNR oracle (all six frames), context/expiry/worker
  tests, CAL regressions, and Windows fixture Git conversion controls added.
  The raw-byte provenance guard is unchanged. A dedicated Windows fixture
  regression and focused B02 job plus bounded full-suite timeout headroom and
  synthetic JUnit artifacts provide exact-head evidence on subsequent CI.
  No broad CI consolidation or C03 optimization.
- No independent full local execution in this environment (private repo
  reachable through connector only; local Git cannot resolve GitHub).
  Hosted CI must be inspected at the exact corrected head. Do not accept B02
  or unblock B06 integration until applicable checks and source review pass.
