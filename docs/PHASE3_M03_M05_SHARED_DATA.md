# Phase 3 plan: M03 and M05 on the shared market-data service

Status: **plan only, nothing implemented.** Base: Phase 2 (`12f24d8`, PR69).
No merge to main, no orders, synthetic by default, provider activation stays
owner-only.

## Rules for the phase

- One `ConnectionManager` and one ProjectX session, owned by `MarketDataService`.
  No second login or hub: ProjectX would replace one of them.
- Reuse existing engines. No new strategy rules, thresholds or step definitions.
- Never fill a missing input with synthetic data on the practice source.
- Missing or unapproved inputs show `UNAVAILABLE` or `WITHHELD` with a reason.
- M01/M02/M04 behavior and response times must not regress.

## M03: premarket scenarios (can be built now)

The chain already exists and is used by `src/live_first_app.py`:

`view -> Orchestrator.consume -> Publication -> PremarketRefresh.tick ->
report_from_publication -> build_scenario_report`

The report is `informational`, `actionable=False`, and strips entry, stop,
target and setup state.

Work:
1. Let the service hand a detached view to subscribers, built once per cycle,
   with `provider_expires_utc` computed as `live_first_app` does.
2. Run one `Orchestrator("live")` on its own thread from those views. It must
   not hold the store lock while analysing.
3. M03 panel: request a refresh, poll it, show the report or its fixed reason.
4. Keep the synthetic path unchanged.

To establish first, offline with the rehearsal harness, before wiring the UI:
- Whether 7 days of 1m history is enough for the engine, and what it reports
  when it is not.
- Holiday and halt gaps: the orchestrator takes `approved_gaps` at construction;
  they must be the service's classified closures, including later ones.
- CPU cost beside M01/M02/M04. A full strategy run could bring back the latency
  and GIL contention fixed in `7b04d3e`; measure request times with it running.
- Level parity: the report's sidecar levels (`contextual_publication`) must equal
  M02's for the same cutoff.
- Restart behavior on reconnect, contract change and `completed_prefix_changed`.

Acceptance: offline tests with a fake provider for the above and for the
fail-closed reasons; security regression; then one owner-supervised run.

## M05: strategy monitoring (blocked for real data)

`standalone/m05/monitor.py` consumes per-bar fields that only its synthetic
`fixture()` supplies: `boundary`, `level`, `mss`, `extreme`, `atr`, `median`,
`first`, `third`, `linked`, `penetration`, `far`, `previous_full`.
`standalone/m05/README.md` states they are not discovered or approved live rules
and that R1-R4 entry qualification is withheld. The M03 report likewise records
location significance (C01 D04), step definitions (D06-D14) and invalidation as
open owner decisions.

So the monitor cannot be truthfully evaluated on real bars yet.

Can be done now (M05a, context only):
- On the practice source, show shared signed SNR and M02 levels, with the setup
  state `UNAVAILABLE: step definitions not approved`.
- Keep the synthetic replay, clearly labelled as synthetic.

Needs the owner first (M05b):
- Decisions on C01 D04 and D06-D14, and R1-R4: which level anchors a setup; how
  MSS, linked FVG, acceptance, retest and invalidation are measured; which ATR
  and median; the time window.
- Then a feature adapter with tests from owner-approved examples.
  `entry_eligible` and `entry_activation` stay `False`.

## Order

1. M03 offline findings, then wiring.
2. M05a.
3. M05b only after the decisions.
