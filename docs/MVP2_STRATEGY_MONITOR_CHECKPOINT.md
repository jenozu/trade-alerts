# C01–C07 / MVP2 — strategy monitor component checkpoint

Status: independently runnable **offline practice component** published; full MVP2 acceptance and dashboard integration **not complete**.

## Exact references
- Trade Alerts PR61 base: `e279303ea336cb625a3620f8b7b0a72237a43a2e`.
- Trade Alerts PR41 setup label helper: `f1a8fccce9985908c8d453e50b88995d85885043`. Preserved, not modified.
- Trade Brain C01-policy-v1.0 source: `1af7d5860e49eb0ccb9127c5cdbabea582daf15f`; PR5 head checked `0780574f954eb8c4220db1b5ece6f9d19af48ccc`.
- Trade Brain C02 PR12 head checked `35a7965e5e6483b2ea4f7f3019dc0249fdb15580`. Its rules record `entry_activation:false`.
- C03 research PR7 is documentation-only. No performance optimization without measured integrated bottleneck.
- No modifications to Topstep, MVP1 calculation engines, chart integration, MVP3 journal/analytics, provider or order interfaces.

## Run
From repository root on Python 3.11+:

```sh
python -m app_modular.strategy_monitor
python -m unittest discover -s tests/modular_app -p 'test_strategy_monitor.py' -v
```

This component uses only Python standard library, `zoneinfo`, deterministic fabricated inputs and a local in-memory event sink. No live or actual market data is accessed. No network, account activity, notifications, chart changes or orders.

## Functionality

- Supports the original two setup families only.
- Reversal: ARMED → LIQUIDITY_REACHED → SWEEP_CONFIRMED → DISPLACEMENT_CONFIRMED → MSS_CONFIRMED → WAIT_RETEST → RETEST_HOLDS → ENTRY_VALID.
- Continuation: ARMED → LEVEL_REACHED → DISPLACEMENT_BREAK → ACCEPTANCE → WAIT_RETEST → RETEST_HOLDS → MICRO_BOS → ENTRY_VALID.
- At most one approved next-state change per new completed synthetic evidence event. The caller must supply the exact synthetic MNQ identity; a completed/fresh flag; a timezone-aware cutoff; monotonic causal bar receipt and evidence receipt; and a fixture-provenance assertion.
- [09:30, 10:30) Eastern entry window, expiry at 10:30; invalidated/missed/identity failure remain terminal; no automatic rearm.
- Local in-memory event log prevents repeated emission of a transition. No external notifications.
- **ENTRY_VALID in a synthetic demonstration does not grant READY or entry eligibility.** `entry_eligible:false` and `entry_activation:false` are immutable output fields. Complete entry geometry, setup qualification, risk and rearm remain blocked by C01 residual R1–R4.
- This consumes synthetic prequalified event labels; it does not calculate sweep, displacement, linked FVG, micro BOS or actual momentum. Original signed SNR formula, six timeframes and strict ±1.25 classifications remain untouched.

## Status matrix

| Task | Delivered at this checkpoint | Incomplete/deferred |
|---|---|---|
| C01 | Normative policy pinned and residual gates honored | Formal scoped coordinator acceptance, R1–R7 |
| C02 | Synthetic ordered/negative test inputs; existing PR12 untouched | Integrating validated candle primitives and real causally linked candidate evidence |
| C03 | Existing performance research reviewed | New measurements, optimization only after profiling actual bottleneck |
| C04 | Ordered state transitions, hold-off, invalidation/expiry/missed | Real READY, executable price geometry; PR41 independent |
| C05 | Causal timestamp, exact identity and completed/fresh checks | Actual continuous scheduling and full real-data provenance |
| C06 | Deduplicated in-memory test sink | External delivery prohibited |
| C07 | Offline synthetic demo and focused tests | Hosted CI, dashboard integration, full end-to-end acceptance |

## Verification and restrictions

Local prototype of the same transition contract passed seven unit tests and displayed both practice family traces. The GitHub-published module and tests must be **separately verified at exact published SHA**; do not represent local prototype testing as hosted verification. Local container could not access github.com DNS; GitHub connector used for branch/commit persistence. No merge or live activation permitted.

Next: inspect hosted CI results on exact head; correct demonstrated failures; integrate M05 only through an explicit isolated shared-interface review. Do not invent C01's residual definitions or bypass safety by interpreting caller-supplied event flags as actual qualification.
