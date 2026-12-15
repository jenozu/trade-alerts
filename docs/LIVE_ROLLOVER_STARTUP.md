# Rollover-based live startup (controlled initial live testing)

Status: approved by the project owner on 2026-12-14 as **Option 1** for controlled,
read-only initial live testing. Local branch only; not pushed or merged.

## What it does

By default the live feed (`ConnectionManager`) warms up on a rolling 14-day
window of 1-minute history for the active contract. That default is unchanged.

When the app is started with `--rollover-start <reviewed JSON>` (Windows:
`Start-TradeAlerts.ps1 -RolloverStart ...`), history is never requested from
before `history_start_utc`, and only for the exact `contract_id` named in the
record. If ProjectX reports a different active contract, the feed refuses with
`rollover_start_contract_mismatch` and stops retrying: the record is never
reused for another contract. A start earlier than the rolling window never
widens the window.

Nothing else is relaxed:

- Every 1m gap must still match an explicitly approved closure (`--approved-gaps`).
  Unexplained gaps still block analysis. No candles or prices are fabricated.
- December and March prices are never combined.
- Actionable analysis (scenarios, levels, entries) stays suppressed until all six
  signed SNR timeframes are available, exactly as before.

`feed_minimum_bars` in the record replaces the feed-level 3,600-bar minimum for
this mode only. 3,600 bars equals 15 × 4h bars, which is the 4h signed SNR
warmup. That requirement is still enforced by the runtime gate, because analysis
needs the 4h reading to be available. The lower feed-level value only allows
market data and warmed timeframes to be shown while 4h warms up.

## The record in use: `config/live_rollover_start.MNQH27.json`

| Field | Value |
|---|---|
| Contract | `CON.F.US.MNQ.H27` (MNQ March 2027, shown as MNQH7) |
| History start | `2026-12-13T23:00:00Z` = Sun 2026-12-13 18:00 ET, the Globex open of trade date 2026-12-14 |
| Feed minimum bars | 15 (one 1m SNR warmup; see above) |

### How the start timestamp was verified (2026-12-14, read-only, in memory)

The start was **not** chosen by looking for where missing candles stop. Per-session
1m volume for MNQZ26 and MNQH27 was compared using ProjectX history:

| CME trade date | H27 share of Z26+H27 volume | H27 minutes present / expected |
|---|---|---|
| 2026-12-09 | 0.6% | 1240 / 1380 |
| 2026-12-10 | 0.8% | 1272 / 1380 |
| 2026-12-11 | 1.2% | 1368 / 1380 |
| **2026-12-14** | **54.2%** | **1380 / 1380** |
| 2026-12-15 (partial) | 72.7% | 49 / 49 |

2026-12-14 is the first session in which H27 volume exceeded Z26 volume, and
ProjectX reports H27 as the active contract. The start is the open of that
session. The fact that H27 has full minute coverage from there on is a consequence
of liquidity moving to the new contract, and it confirms the choice. It is not
how the start was chosen.

Note: CME's nominal roll date for this cycle (Thursday Dec 10, 8 days before
the Dec 18 expiry) was not where volume actually moved. The volume crossover is
the data-verified point.

The 1,060 missing H27 minutes before the roll were **not** approved. They fall
outside the history window and are never requested.

## Approved closures: `config/live_approved_closures.2026-12-14_to_2026-12-23.json`

These are only the scheduled CME Globex equity-index closures from
`config/sessions.yaml` (daily 17:00–18:00 ET halt Mon–Thu; weekend
Fri 17:00 ET – Sun 18:00 ET):

- daily halts 2026-12-14, 15, 16, 17, 21, 22 and 23
- the weekend 2026-12-18 17:00 ET to 2026-12-20 18:00 ET

The file was checked against the CME holiday calendar: no holiday changes
equity-index hours before Christmas Eve, Thursday 2026-12-24, which has an early
close. **The file deliberately stops before the Dec 24 session.** A new reviewed
file is needed for Christmas/New Year hours. A test (`test_shipped_closures_are_scheduled_cme_halts_only`)
asserts that every entry is a scheduled halt or weekend.

## Warmup requirement per timeframe

The signed SNR is `(close - close[14]) / ATR(14)`, with Wilder ATR (RMA) seeded
by the simple mean of the first 14 true ranges (`ta.atr` semantics; the first
bar's TR is high - low). From `src/signed_snr.py`:

- First ATR: bar 14. First SNR value: **bar 15** (`close[14]` needs 14 prior closes).
- `change` from bar 16; `slope` (3 bars) from bar 18.
- Higher timeframes are built only from **full** buckets with every 1m bar
  present. Since the SNR remediation ([LIVE_FIRST_SNR_REMEDIATION.md](LIVE_FIRST_SNR_REMEDIATION.md)),
  4h buckets are CME session aligned (18:00, 22:00, 02:00, 06:00, 10:00 ET and a
  shortened 14:00–17:00 ET final bucket), so the daily halt no longer falls inside
  a 4h bucket: 6 per session instead of 5.
- In rollover mode the signed SNR is additionally seeded from the same contract's
  verified history before the observation start, so all six timeframes are
  available from the first view; the table and dates below describe the
  unseeded behaviour (seed unavailable or refused). Holiday closures in the seed
  window come from a reviewed file (`--seed-closures`, Windows
  `-SeedClosures config\live_seed_closures.MNQH27.json`); without it the seed
  starts after the latest holiday.

| Timeframe | Bars needed | Market time needed | Status at 2026-12-14 19:10 ET |
|---|---|---|---|
| 1m | 15 | 15 min | available |
| 5m | 15 | 75 min | available |
| 15m | 15 | 3 h 45 min | available |
| 30m | 15 | 7 h 30 min | available |
| 1h | 15 | 15 h | available |
| 4h | 15 | 15 full 4h buckets = 5 per session × 3 sessions | **warming up, 5 / 15** |

With no unexplained gaps, the 4h reading becomes available after the 16:00–20:00 UTC
bucket on **Wednesday 2026-12-16 (3:00 PM ET)**. Only then can analysis leave
NO ANALYSIS, and only if the engine's own session-coverage and data-quality checks
also pass.

**Parity caveat.** The RMA keeps the influence of its seed: the seed weight is
(13/14)^n, below 5% after about 40 bars and below 1% after about 62 bars. Readings
from a fresh contract start follow the formula exactly but can differ from a
chart that has years of history until about 60 bars per timeframe have passed (about
12 sessions for 4h). Validate Pine parity only after that point.

## Dashboard behaviour while warming up

- Live candles, the provisional candle, the exact contract and the **market data
  feed** state (connection, freshness, ages) are always shown.
- A **WARMING UP** banner lists timeframes that are not ready, with
  completed/required bars.
- Warmed timeframes show their validated completed signed SNR, labelled
  "context only". Timeframes that are not ready show WARMING UP n/15. No zeros or
  partial values are shown.
- Setup status stays **NO ANALYSIS**. Levels, overlays, scenarios and export stay
  suppressed.

These display fields (`warmup`, `warmup_snr`, `analysis_gate`, `provider_feed`)
are added to the API bundle only. They are not part of the snapshot wire
contract, and they are excluded from session recording.

## Starting it

```powershell
.\scripts\windows\Start-TradeAlerts.ps1 -Mode live -Subscription sim `
  -ApprovedGaps config\live_approved_closures.2026-12-14_to_2026-12-23.json `
  -RolloverStart config\live_rollover_start.MNQH27.json
```

Read-only market data only. The app has no order, position or account endpoints.

## Future decision (requires approval): cross-contract continuity

Continuous history across contracts (for example Z26 before the roll and H27
after) would give full warmup immediately at each roll. It requires an approved
method (unadjusted splice vs back-adjustment by roll spread, the roll rule,
and how SNR/ATR treat the roll boundary). `src/rollover.py` already contains
research-side stitching helpers, but **no cross-contract prices are used in live
mode**. This is open for the analysis-engine owner and project owner.

At the next roll (H27 → M27, around March 2027), either issue a new reviewed
rollover record or decide continuity first.

## Defects found during live testing (for the independent audit agent)

1. **Partial quotes**: `GatewayQuote` updates often omit `lastPrice`
   (bid/ask only). `CandleStore.ingest` indexed all three fields and raised
   `KeyError`, so the stream manager reconnected forever. Fix: present
   fields are merged onto the previous quote, and a field never received stays
   `None`. Per-field timestamps (`quote_field_times`) mean a carried-forward
   value keeps its original time. Older updates are ignored. Quotes never build
   candles. Commit 3645b6c, plus a follow-up for per-field times.
2. **Batched trades**: `GatewayTrade` delivers a list of prints per message,
   and the code expected one dict (`invalid_event_shape`). Fix: each print in the
   list is validated individually; an empty list is ignored. Commit 3645b6c.
3. **Feed starvation in the app**: `live_first_app` called `step()`, which
   handles one hub event, once per second, while the hub delivers about 10 events
   a second. The backlog grew without limit, so every trade became late and the
   app reported `trade_stream_stale` permanently. The 2-minute connectivity
   diagnostic did not catch this because it steps every 0.2 s. Fix: a dedicated
   feed thread drains the stream; analysis takes detached views under a lock.
4. **Misleading warmup state**: while any SNR timeframe was warming up, the runtime
   fed the engine "disconnected" (which is how analysis is suppressed). The
   dashboard therefore showed "disconnected / stale" and hid valid warmed readings.
   The suppression is unchanged; the bundle now carries the real provider feed
   state and per-timeframe readiness for display.
5. Observed, not changed: many trades are exact duplicates by
   (timestamp, price, size, type). No unique trade id is documented, so the store
   flags `indistinguishable_trade_duplicates` and provisional volume remains
   uncertified (`None`), as designed.
