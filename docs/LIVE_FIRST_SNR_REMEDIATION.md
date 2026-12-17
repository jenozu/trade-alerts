# Live First signed SNR remediation: session-aligned 4h and same-contract ATR seed

> **Historical evidence — policy superseded 2026-12-16.** The observations,
> six-sample numerical acceptance and session-alignment evidence below remain
> scoped to the previous checkpoint. The historical omission and holiday
> permissions described below are NOT approved for current use. The owner-
> approved [A05 policy](A05_SNR_OWNER_POLICY.md) is authoritative: zero
> unexplained omissions by default, no candidate holiday permission, and no
> production opt-in to the bounded historical ATR-only exception. Historical
> availability estimates below are not promises under the stricter policy.

Baseline: `integration/live-first-core-mvp` at `6c89036d588ed687855ccd410a5e486c4ebafdb4`.
Draft PR: jenozu/trade-alerts#39.

Scope: the two approved SNR correction priorities (Trade Brain, *SNR Verification
Findings* and *Strategy Owner Decisions*, checkpoint `75a39731`), plus the final
acceptance checks. These are **unchanged**:

- the signed formula `(Close − Close[14]) / Wilder ATR(14)`;
- the SMA-14 seed and RMA smoothing;
- the 14-bar lookback;
- the strict ±1.25 thresholds;
- the six timeframes.

## 1. CME session-aligned 4h candles

`src/live_contracts.py` owns one session calendar. The aggregator, the candle
validator and the SNR validator all use it.

- The CME Globex equity session opens 18:00 America/New_York and closes 17:00 the
  next day. The 17:00–18:00 ET maintenance halt falls between sessions.
- 4h buckets open at 18:00, 22:00, 02:00, 06:00, 10:00 and 14:00 ET. The final
  bucket is **shortened to 14:00–17:00 ET** by the session close.
- Boundaries are computed in ET wall-clock time, so the UTC anchor moves with DST:
  23:00Z in EST, 22:00Z in EDT. CME's weekly schedule puts DST changes inside the
  weekend closure.
- 1m–1h session buckets equal UTC buckets and are unchanged.
- `validate_candle` requires a 4h candle to open on a session boundary and close at
  its bucket close (4h, or 3h for the final bucket).
- `validate_snr` uses the same close for completion timing and history causality.
- `aggregate()` keeps the full-bucket rule and the closure classification.
- The halt holds no 4h bucket. The provisional 4h candle uses the shortened bucket.

### Backward compatibility with UTC-aligned 4h records

Ledgers recorded before this change hold legacy 4h candles and SNR readings on
full UTC buckets, opening at 00/04/08/12/16/20 UTC. A UTC 4h open never coincides
with a session 4h open (22:00 or 23:00 UTC + 4k hours), so a record's convention
is unambiguous.

- `legacy_utc_4h_records()` is a read-only scope. Inside it, the validators accept
  exactly the legacy shape (UTC open, nominal 4h close) as well as session-aligned
  records.
- `SessionStorage.verify()`, the only stored-record path that re-validates, runs
  its audit inside that scope.
- Live aggregation, publication and recording stay strict, so a new legacy-shaped
  4h candle is refused.

Verified two ways:

- **Recorded with the baseline code.** A synthetic session was recorded with the
  baseline code: 7 snapshots, 43 legacy 4h candles, and an available 4h SNR with
  UTC history. It was then opened with this branch. `verify`, `snapshots_at`,
  `latest_snapshot_at`, `bundle_at`, `candles_at` for all six timeframes,
  `recovery_state`, and market replay in blind and review modes all succeed.
  Before the fix, `verify` failed.
- **Unit test.** `test_legacy_utc_4h_records_are_read_only_compatible`.

The committed canonical snapshot fixtures contain no timestamped 4h record (4h is
in warmup), so they are unaffected.

## 2. Same-contract ATR initialization before the observation start

In rollover mode (`--rollover-start`), the app enables
`ConnectionManager(snr_seed_days=90)`, an explicit opt-in. It builds one seed per
contract store.

1. **Observation start.** The observation start S is the reviewed rollover start.
   If the rolling 14-day window starts later, S moves forward to the next 18:00 ET
   session open. It never moves earlier.
2. **Fetch.** The adapter fetches the exact contract's 1m bars and native
   5m/15m/30m/1h/4h bars for [S − 90 days, S). It is read-only and keeps the data
   in memory.
3. **Build and cross-check.** Higher timeframes are built from 1m bars in session
   buckets. Buckets where only some minutes traded are allowed. Every bucket must
   equal ProjectX's native bar (identical bucket set, OHLC and volume).
4. **Explain every gap.** Agreement alone cannot reveal an interval missing from
   both the 1m and the native history. Every interval without bars must also be
   explained by one of:
   - the regular schedule (daily halt, Friday 17:00 to Sunday 18:00 ET weekend);
   - a **reviewed closure** for holiday early closes (`--seed-closures`; reviewed
     file `config/live_seed_closures.MNQH27.json`, the Thanksgiving 2026 halt at
     13:00 ET and early close at 13:15 ET);
   - a no-trade run of at most `SEED_MAX_NO_TRADE_MINUTES` = 59 scheduled trading
     minutes. This covers thin deferred-month trading; the observed maximum was 27
     minutes across 7,863 accepted runs.
5. **Verified suffix.** A disagreement or an unexplained interval excludes itself
   and everything before it. The seed is the **longest verified suffix**, starting
   at the next session open. An unexplained interval before S, or no remaining
   bars, refuses the seed. The newest 500 bars per timeframe are kept.
6. **Explicit gap list.** The seed carries `start_utc`, `end_utc` = S, `candles`,
   `explained_gaps` and `diagnostics`. `explained_gaps` lists exactly the gaps the
   adapter explained. `diagnostics` reports counts only: no-trade runs, the longest
   run, and reviewed closures used.
7. **Runtime approval.** `seed_inputs()` approves only the listed gaps. The list
   must equal the seed's actual gaps plus the interval to S. Any unlisted, missing
   or extra gap raises `unexplained_seed_gap`.
   - The seed-to-live junction is classified only when the live frame starts
     exactly at S. Any other gap stays unknown and blocks the reading.
   - The seed feeds signed SNR **only**. It is never used for published candles,
     structure or the engine.
8. **Isolation.**
   - Seed bars must close by S, and live bars must open at or after S.
   - The candle identity check refuses a seed for another contract.
   - A contract change creates a new store with no seed, and the reviewed rollover
     record then refuses the other contract
     (`test_contract_change_drops_the_seed_and_never_reuses_it`).
   - A changed seed starts a new epoch.
   - A seed is refused in synthetic mode.
9. **Failure is non-fatal.** If the seed fails, SNR warms from observed bars only,
   which is the previous behaviour.

## 3. Acceptance criteria

### Revised criteria (adopted 2026-12-15 by the coordinator and owner)

| Standard | Fields | Criterion |
|---|---|---|
| Same-data mathematical verification | ATR, SNR, change, slope | ≤ 1e-9 absolute |
| | direction | exact |
| TradingView vs ProjectX | contract, candle boundaries, OHLC | exact |
| | ATR | ≤ 0.05% relative |
| | SNR, change, 3-bar slope | ≤ 0.001 absolute |
| | direction | exact |

**Rationale.** Same-data checks isolate the implementation. Identical inputs must
reproduce the formula to floating-point precision, and 1e-9 is far tighter than
any decision. Cross-provider checks compare two independent data sources. In the
15m and 4h cases, both sources agree on every OHLC of the reference bars. The
remaining differences come from older candle history that the RMA still weights.
They are small relative to ATR and are not a defect in the construction or the
formula. Those residual differences are 0.008% and 0.027% of ATR, and ≤ 6.4e-4 in
SNR, against a ±1.25 decision threshold. The owner decided not to investigate
those historical price differences further.

### Original provisional criteria (historical evidence, superseded)

OHLC exact, ATR ≤ 1e-4 absolute, SNR/change/slope ≤ 1e-5 absolute, direction
exact. Under these, the first remediation run (2026-12-15, commit `dfacd68`) passed
1m, 5m, 30m and 1h. 15m failed on ATR (5.54e-3), SNR (9.69e-5) and change
(5.55e-5). 4h failed on ATR (9.24e-2), SNR (6.42e-4), change (3.15e-4) and slope
(2.14e-4). Production vs native in that run (native from 2026-06-01, a different
history start) matched within 7.1e-8 on ATR and 3.4e-10 on SNR.

## 4. Results (final run, 2026-12-15 21:09 UTC, MNQH27, read-only)

**Seed.**

- Requested start 2026-09-14 22:00Z.
- The verified start was 2026-10-16 22:00Z, because of a provider 1m-vs-native
  disagreement that day.
- Bars kept: 500 per timeframe on 1m–1h, and 238 on 4h.
- 7,863 no-trade runs were accepted. The longest was 27 minutes.
- Both reviewed closures were used.
- Without the reviewed closures, the seed falls back to starting after
  Thanksgiving, on 2026-11-29. That leaves 30m 460, 1h 230 and 4h 60 bars.

**A. TradingView vs ProjectX** (the six recorded reference samples; production
path):

| TF | Bar (UTC open) | ATR rel. | ΔSNR | Δchange | Δslope | Label | Revised | Original |
|---|---|---|---|---|---|---|---|---|
| 1m | 12-15 02:11 | 0.0000% | 5.0e-13 | 2.7e-13 | 4.3e-13 | bearish = | **PASS** | PASS |
| 5m | 12-15 01:55 | 0.0000% (1.27e-5 abs) | 9.5e-7 | 1.4e-7 | 2.3e-7 | bearish = | **PASS** | PASS |
| 15m | 12-15 01:45 | 0.0083% | 9.7e-5 | 5.6e-5 | 7.8e-6 | neutral = | **PASS** | FAIL |
| 30m | 12-15 01:30 | 0.0000% | 1.2e-13 | 1.2e-13 | 1.8e-13 | bearish = | **PASS** | PASS |
| 1h | 12-15 01:00 | 0.0000% | 1.4e-13 | 3.6e-13 | 4.8e-13 | bearish = | **PASS** | PASS |
| 4h | 12-14 19:00 (14:00 ET) | 0.0265% | 6.4e-4 | 3.2e-4 | 2.1e-4 | bearish = | **PASS** | FAIL |

Contract, candle boundaries and OHLC are exact for all six samples. This is
evidence for these six samples only. It is not a claim of parity on other bars,
dates or contracts.

**B. Same-data verification** (every completed bar; 1e-9 absolute, exact direction):

| TF | S1: repository vs independent replica (same inputs) | S2: production vs ProjectX native (same history) |
|---|---|---|
| 1m | 3,195 readings, max ΔSNR 0 | 2,709 bars, max Δ 0 |
| 5m | 1,027, 0 | 541, ATR 7.1e-15, SNR 4.4e-16 |
| 15m | 666, 0 | 180, ATR 1.4e-14, SNR 4.4e-16 |
| 30m | 576, 0 | 90, 0 |
| 1h | 531, 0 | 45, 0 |
| 4h | 235, 0 | 11, 0 |

All PASS. S2 additionally showed no price mismatches, no direction mismatches, and
no bars missing on either side.

**Near threshold.** Pine comparison operators round float operands to nine
fractional digits (Pine docs, *Type system › float*). Python compares strictly,
which is unchanged. The two can disagree only when 0 < |SNR| − 1.25 < 5e-10.
Unit tests pin both behaviours, the exact band, and an end-to-end reading at
exactly 1.25, which is neutral in both. Across all 6,230 production readings:

- the closest reading was 1.5e-4 from the threshold;
- none was within 1e-6;
- none fell in the disagreement band.

**Performance** (live app, read-only, sim subscription, 2026-12-15 ~16:15 ET):

| | Baseline `6c89036d` (no seed) | This branch |
|---|---|---|
| Seed fetch + build | n/a | 40.0 s, once (about 36 throttled REST requests) |
| First published bundle | 6.3 s, 4h warming up, NO ANALYSIS | 56.5 s, all six SNR available, gate ready |
| Processing per cycle | 1.0 s median (engine idle in warmup) | 11.3 s median, 11.5 s p95 |
| SNR share of a cycle | 0.50 s | 0.82 s (synthetic, same size) |
| Publication age at poll | 1.2 s median, 2.8 s max | 1.1 s median, 2.6 s max |
| `completed_bar_expired` polls | 0 of 209 | 169 of 253 |

The seed adds about 0.3 s of SNR work per cycle and about 50 s once at startup.
Its main effect is that analysis becomes ready at startup instead of after 4h
warmup. The full strategy engine then runs every cycle, taking about 10.5 s of the
11.3 s. That exceeds the 15 s provider-receipt deadline in most polls, so the API
withholds the bundle as `completed_bar_expired`. This is the engine's existing
processing cost, which the baseline would also show once 4h warmed up. It is not
an SNR cost. It is listed as an integration blocker below. The freshness safeguard
was not relaxed.

**Provenance tests on Windows.** The four `test_isolated_cache_replay` and
`test_linked_derivation` failures come from the machine's **system** git
configuration (`core.autocrlf=true`), which rewrites the test fixtures' temporary
repositories. With `GIT_CONFIG_NOSYSTEM=1`, all 22 tests in those files pass. No
code or provenance check was changed.

## 5. Tests

`tests/test_snr_remediation.py` (33 tests, synthetic and mocked, no network) covers:

- session buckets and DST, the halt, and 4h validation;
- aggregation;
- the seed's verified suffix and refusals;
- simultaneous omissions, reviewed closures, bounded no-trade runs and the
  trailing interval;
- unlisted-gap refusal;
- joins and the junction;
- contract change and isolation;
- adapter settings;
- runtime use of the seed;
- legacy UTC 4h records;
- near-threshold classification.

**Real-backend browser check.** In CI run 49642809078, line 139 of
`scripts/check_dashboard_workspace_browser.py` failed. Its `.banner` locator also
matched the UPDATING status banner.

- The check now targets the mode banner exactly
  (`.banner:not(.updating):not(.warming)`) and requires exactly one.
- It still asserts "Backend engine output".
- The production UPDATING and WARMING UP banners and their safeguards are
  unchanged.

## 6. Remaining limitations

- **Publication freshness with analysis active.** With all timeframes ready, the
  engine's ~11 s cycle leaves the published bundle expired in most polls (see
  Performance). This needs an engine or publication change outside the SNR scope.
- **Cross-provider agreement is evidenced only by six samples** on one date.
- **Holiday early closes need reviewed closures.**
  - Live: early-close buckets stay excluded unless approved, which fails closed.
  - Seed: without a reviewed closure, the seed starts after the holiday.
- **Simultaneous omissions are only partly detectable.** A simultaneous provider
  omission of at most 59 minutes inside a session cannot be told apart from a
  no-trade interval. It is accepted and counted, never silently. The effect is
  limited to ATR initialization and decays as (13/14)^n.
- **The seed depends on ProjectX history.** Minute-history depth and consistency
  determine the verified start.
