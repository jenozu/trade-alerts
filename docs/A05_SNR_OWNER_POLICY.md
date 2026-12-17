# A05 owner-approved historical initialization policy

Owner authorization: 2026-12-16, A05 remediation conversation. Existing PR39
baseline e03ef67a2d34afa7f9d64b7e3612c3b6afe8f62a. No merge or A07 authorization.

- D1: Conservative fallback until authoritative, product-specific CME MNQ
  evidence is available. No unverified holiday permission is activated.
- D2: Zero unexplained historical omissions by default. An optional 59-minute
  consecutive scheduled-minute exception is ATR-only and requires separate
  explicit owner authorization. Production manager/CLI cannot enable it in this
  checkpoint; builder and runtime options are default false and exercised
  synthetically only. Strict runtime also checks that listed gaps are entirely
  outside scheduled trading, and refresh cannot relabel stale seeded values.
- D3: Longest cross-checked same-contract suffix, then shorter strict seed,
  then observed candles only. No cross-contract continuity.
- D4: Isolated corrections and synthetic CI on PR39 only. Preserve original
  signed close[14]/Wilder ATR(14), thresholds strictly > +1.25 / < -1.25,
  six timeframes and accepted reference-sample scope.

## Calendar provenance

The candidate file config/live_seed_closures.MNQH27.json contains:
[2026-11-26T18:00Z, 2026-11-26T23:00Z) and
[2026-11-27T18:15Z, 2026-11-29T23:00Z).
Official reference: https://www.cmegroup.com/trading-hours and MNQ contract
specifications https://www.cmegroup.com/markets/equities/nasdaq/micro-e-mini-nasdaq-100/specs.
Product-specific historical holiday rows were not directly verified.
Candidate status: unverified, owner withheld activation. Passing the candidate
file grants zero permissions. The regular Sunday–Thursday 18:00 ET session
open, 17:00 ET close, weekday/weekend and DST rules are used. Any future
holiday activation requires documented product/contract scope, exact UTC
intervals, official evidence, contradiction checks and separate owner approval.

## Evidence and limitations

Native OHLCV agreement from the same provider cannot prove missing minutes
had no trades. The builder scans leading, internal and trailing intervals;
retains the suffix after the latest unexplained omission or discrepancy;
rejects if no verified suffix exists. A bounded exception reports count of
runs, cumulative omitted minutes, longest run and affected buckets per
timeframe over the retained suffix (before the per-frame bar cap). These are
uncertainty diagnostics, not confirmed no-trade counts. No live omission
permission is added. If any retained omission is accepted in an explicitly
authorized future use, all historical seed bars are ATR-only: momentum
lookback, change and slope use observations only. This can require the full
15/16/18 observed bars. The ATR itself remains an estimate subject to missing
historical data; no cumulative error bound is asserted.

The runtime requires a current completed observed bucket for seeded readings,
does not publish seed candles, and falls back to independently validated
observations if the seed contract/policy is invalid. Diagnostics are display
only; no recording of provider data or lease changes. Contextual runtime
independence is owned by PR40 and needs combined synthetic verification in
A07. Existing legacy UTC 4h read compatibility is unchanged.

## Coordinator integration gate

Pin the final reviewed PR39 SHA and verify all applicable synthetic hosted
workflows at that SHA. Do not begin A07 until A05 acceptance and the other
dependencies (including A06) are confirmed. A07 must preserve PR40 independent
context publication, seed/observation isolation, live integrity, atomic bundle
and original deadline safeguards; verify full combined tests. No merge, live
reliance, provider data collection or historical exception activation authorized.
