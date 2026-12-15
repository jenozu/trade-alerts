# Live First signed SNR remediation — session-aligned 4h and same-contract ATR seed

Baseline: `integration/live-first-core-mvp` at `6c89036d588ed687855ccd410a5e486c4ebafdb4`.
Scope: the two approved SNR correction priorities (Trade Brain, *SNR Verification
Findings*, *Strategy Owner Decisions*, checkpoint `75a39731`). The signed formula
`(Close − Close[14]) / Wilder ATR(14)`, the SMA-14 seed and RMA smoothing, the
14-bar lookback, the strict ±1.25 thresholds, the six timeframes and the numerical
tolerances are unchanged.

## 1. CME session-aligned 4h candles

`src/live_contracts.py` owns one session calendar used by the aggregator, the
candle validator and the SNR validator:

- The CME Globex equity session opens 18:00 America/New_York and closes 17:00 the
  next day; the 17:00–18:00 ET maintenance halt is between sessions.
- 4h buckets open at 18:00, 22:00, 02:00, 06:00, 10:00 and 14:00 ET. The final
  bucket is **shortened to 14:00–17:00 ET** by the session close.
- Boundaries are computed in ET wall-clock time, so the UTC anchor moves with DST
  (23:00Z in EST, 22:00Z in EDT). CME's weekly schedule puts DST changes inside the
  weekend closure, so no trading session spans a change.
- 1m–1h buckets: the session opens on a whole hour in both EST and EDT, so session
  buckets equal UTC buckets and are unchanged.
- `validate_candle` requires a 4h candle to open on a session boundary and close at
  its bucket close (4h, or 3h for the final bucket). Legacy UTC 4h candles are
  refused.
- `validate_snr` uses the same close for completion timing and history causality:
  a completed 14:00 ET reading is valid at 17:00 ET, not 18:00.
- `aggregate()` keeps the full-bucket rule (a live bucket with a missing minute is
  excluded) and the closure classification (each omitted bucket must intersect an
  approved base closure). The halt holds no 4h bucket, but its 1m closure must still
  be approved. The provisional 4h candle uses the shortened bucket; there is no 4h
  provisional during the halt.

Holiday early closes are not modelled as extra-short buckets. The affected live
bucket stays incomplete and is excluded unless its closure is approved, as for
every other timeframe (unchanged fail-closed behaviour).

## 2. Same-contract ATR initialization before the observation start

In rollover mode (`--rollover-start`), `ConnectionManager(snr_seed_days=90)`
(explicit opt-in, set by the app) builds a signed SNR seed once per contract store:

1. The observation start S is the reviewed rollover start. If the rolling 14-day
   window starts later, S moves forward to the next 18:00 ET session open. It never
   moves earlier, and the live history window never widens.
2. The adapter requests the exact contract's 1m bars and native 5m/15m/30m/1h/4h bars
   for [S − 90 days, S), read-only and in memory.
3. Higher timeframes are built from the 1m bars in session buckets, allowing
   buckets where only some minutes traded. Minutes without trades are absent from
   provider history, on the provider's own bars and on TradingView alike. Every
   bucket must equal the provider's native bar: identical bucket set, OHLC and
   volume.
4. A disagreement excludes that bucket and everything before it. Causes include a
   lost minute, minute history that does not reach back as far as the native
   bars, a misaligned bucket, or a trade in the halt. The seed is the **longest
   fully verified suffix**, starting at the first session open after the latest
   disagreement. If no verified bars remain, it is refused. Nothing is
   forward-filled or fabricated. The newest 500 bars per timeframe are kept, which
   leaves an ATR initialization weight of (13/14)^500.
5. The seed (`start_utc`, `end_utc` = S, candles) travels in the view as
   `snr_seed`. `seed_inputs()` places it before the live frames for the signed SNR
   **only**. It is not used for published chart candles, structure analysis or
   the setup engine.
6. Fail-closed joins:
   - Every seed bar must close by S, and live bars must open at or after S
     (no overlap, no duplicates).
   - Gaps inside the verified seed are provider no-trade intervals.
   - The seed-to-live junction is classified only when the live frame starts
     exactly at S. Any other gap stays unknown and blocks the reading.
   - The candle identity check refuses a seed for another contract.
   - A seed is refused in synthetic mode.
   - A changed seed starts a new warmup epoch.
7. Seed failure (network, refusal) is non-fatal. The feed continues, and SNR warms
   from observed bars only, which is the previous behaviour. `diagnostics()` reports
   only the status (`ready`, `rejected`, `unavailable`, `no_session_open_in_window`),
   never prices.

The ProjectX history requests add about 12 one-off requests at startup (1m in
10-day chunks plus five native series), within the existing 1 request/s throttle.
Completed vs provisional separation, receipt-time causality (seed bars carry the
seed receipt time), exact contract identity and the live missing-data safeguards
are unchanged.

## Verification

Automated (`tests/test_snr_remediation.py`, synthetic and mocked only):

- Session buckets in EST and EDT, and across both 2026 DST weekends.
- The halt.
- Session-aligned 4h candle and SNR validation, including the shortened final
  bar and provisional timing.
- Aggregation (volume conservation, missing minute, approved closure,
  provisional, DST).
- The seed builder: verified suffix, lost minute, shallow minute history,
  misaligned native bars, halt trade, empty refusal and trimming.
- Seed/live joins: no overlap or duplicates, equivalence to one continuous series,
  an unknown junction, and another contract.
- The adapter: one fetch, observation start unchanged, a failure that never blocks
  the feed, explicit settings, and the forward-only alignment.
- The runtime: the seed affects SNR only, published candles stay post-observation,
  and synthetic mode is refused.

Live numerical verification (read-only, in memory, MNQH27, 2026-12-15) reuses the
six-timeframe method and acceptance criteria. Prices are exact. ATR must be within
1e-4. SNR, change and slope must each be within 1e-5. Directional labels must
match exactly.

**A. Recorded TradingView references** (one bar per timeframe, Pine v6
diagnostic on MNQH2027). The production values are from the remediated path.

| TF | Bar (UTC open) | ΔATR | ΔSNR | Δchange | Δslope | Label | Result |
|---|---|---|---|---|---|---|---|
| 1m | 12-15 02:11 | 3.9e-14 | 5.0e-13 | 2.7e-13 | 4.3e-13 | bearish = | PASS |
| 5m | 12-15 01:55 | 1.27e-5 | 9.5e-7 | 1.4e-7 | 2.3e-7 | bearish = | PASS |
| 15m | 12-15 01:45 | 5.54e-3 | 9.69e-5 | 5.55e-5 | 7.8e-6 | neutral = | **FAIL (ATR, SNR, change)** |
| 30m | 12-15 01:30 | 5.4e-13 | 1.2e-13 | 1.2e-13 | 1.8e-13 | bearish = | PASS |
| 1h | 12-15 01:00 | 3.4e-13 | 1.4e-13 | 3.6e-13 | 4.8e-13 | bearish = | PASS |
| 4h | 12-14 19:00 (14:00 ET) | 9.24e-2 | 6.42e-4 | 3.15e-4 | 2.14e-4 | bearish = | **FAIL (ATR, SNR, change, slope)** |

The 4h bar now exists with exactly TradingView's OHLC. Before the remediation,
production had no 14:00 ET 4h bar and no 4h reading. For 15m and 4h the
remediated production values equal ProjectX's own native-bar series: ΔSNR is about
3e-10 on 4h and 0 on 15m. The remaining difference from TradingView is therefore
in older candle history that differs between the two data sources, not in candle
construction, warmup or the formula. It is reported as outside tolerance and was
not tuned away. All six directional labels match. None of the reference values
was within 1e-4 of ±1.25, so the boundary behaviour (Pine rounds float comparison
operands to nine decimals; Python compares strictly) was not exercised live. It
remains covered by the strict-threshold unit tests.

**B. Every completed post-observation production bar vs ProjectX native bars**, from
2026-12-13 23:00Z to the run time. Pass means every field is within tolerance.

| TF | Bars compared | Pass | Max ΔATR | Max ΔSNR |
|---|---|---|---|---|
| 1m | 2,666 | 2,666 | 0 | 0 |
| 5m | 533 | 533 | 7.1e-15 | 4.4e-16 |
| 15m | 177 | 177 | 1.4e-14 | 4.4e-16 |
| 30m | 88 | 88 | 0 | 0 |
| 1h | 44 | 44 | 0 | 0 |
| 4h | 11 | 11 | 7.1e-8 | 3.4e-10 |

No production bar is absent from the native set, and no native bar is absent from
production. All six timeframes were available. The repository and an independent
replica agree exactly.

**Processing cost** (synthetic timing, 14 sessions = 19,320 live 1m rows plus a full
seed of 500 bars per timeframe; aggregate + seed join + six-timeframe SNR): about
4.8 s unseeded vs 5.2 s seeded per cycle (+0.36 s). That is measured on the local
Windows machine while the test suite was also running. The runtime processing
budget is 18 s.

## Limitations

- 15m and 4h TradingView parity remain outside tolerance (see A). Closing that gap
  needs TradingView's own history, not a change here.
- Holiday early-close buckets are not built as shortened live candles. They stay
  excluded and fail closed.
- The seed depends on ProjectX minute-history depth and consistency. On
  2026-12-15 a provider disagreement on 2026-10-16 (native 5m/15m/30m bars held
  trades absent from the 1m history) and the shallower minute history moved the
  verified seed start forward automatically. That still left 238 seed 4h bars.
