# Handoff — Live First data contracts

Branch: feat/live-first-data-contracts (based on main cd8e43158cc31d9dc1ebfcc062c64c34e558bd29).
PR #22 is separate documentation work; reconcile via review, not force-push.
Status: contract foundation proposed; no full phase complete.

Read docs/LIVE_FIRST_DATA_CONTRACTS.md and schemas/live_first/v1.schema.json.
Implementation: src/live_contracts.py (stdlib; no changes to existing engine).
Interfaces: validate_instrument, validate_candle, validate_candle_series,
validate_feed, validate_snr, snr_direction, validate_scenario, validate_drawing,
validate_snapshot, validate_snapshot_sequence, snapshots_visible_at,
stable_drawing_id, topstep_lines, risk_amount, validate_record_event,
validate_event_sequence, canonical_bytes, digest, ContractError.
Fixture module: tests/fixtures/live_first/generate.py (history, aggregate_complete,
session_snapshots, integrity_cases, recording_examples, generate).
Committed JSON: tests/fixtures/live_first/no_analysis.json, ready.json.
Tests: tests/test_live_contracts.py. Run from repo root:
    python -m pytest -q tests/test_live_contracts.py
    python -m pytest -q
Generate fixtures: python -m tests.fixtures.live_first.generate synthetic-output
(no real data, no strategy engine invoked, use a scratch location).

Signed SNR task may start against synthetic history and validate_snr.
Do not modify src/snr.py; build signed calculation separately with 14-period
close difference/Wilder ATR, strict +/-1.25 and six timeframes; obtain original
Pine outputs to establish actual parity. Synthetic manually labelled values
are UI examples only. Dashboard task can start using ready.json, no_analysis.json
and session_snapshots, but do not invent numeric levels or interpret ENTRY VALID
as a fill. No need to connect ProjectX or access a computer for either task.

Feed agent maps exact contract metadata/candles to this contract; ProjectX REST
history and live are one identity namespace only for the exact same contract,
with original data_source retained per candle. No NQ substitution.
Journal/replay/coach use versioned recording envelope, immutable snapshots and
explicit origin. See integration doc for unresolved storage, clock, strategy,
retention and reference validation decisions. Tests not certified at authoring;
check PR test evidence and run full suite before merge. No deployment,
experiments or automatic trading. Do not mark a phase complete.
