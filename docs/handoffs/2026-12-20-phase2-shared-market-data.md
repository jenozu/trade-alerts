# Phase 2 — Shared Read-Only Market Data — Coordinator Handoff

**Status:** IMPLEMENTED, hosted CI PASS. Owner Windows acceptance pending. No merge.

## Provenance and ownership
- Baseline `integration/m01-m07-unified-20261219` @ `77a6355b` (PR68), verified before branching. The previous integration agent reported no Phase 2 work and no Phase 2 branch existed; this branch is the sole Phase 2 implementation.
- Branch `phase2/shared-market-data-20261220`; implementation commit `f405b691`.
- CI: run 50723576111 / job 156521152531 — SUCCESS (Phase 2 tests, unified regression, engine + ProjectX adapter parity, launcher smoke, 7-tab Chromium).

## Delivered
- `unified/market_data.py` shared service; `unified/server.py` routing; `/api/market-data/status`; `--source`.
- Reuses `src/live_projectx.py` (read-only, `live=False`) and the validated six-timeframe signed SNR via `src/live_first_runtime.aggregate/seed_inputs`.
- Synthetic mode byte-identical to the accepted standalone results; all seven modules preserved.
- `START-PHASE2.bat`, `START-PHASE2-PRACTICE-PREPARED.bat`, `TEST-PHASE2.bat`.
- Details: `docs/PHASE2_SHARED_MARKET_DATA.md`; evidence: `docs/verification/2026-12-20-phase2-shared-market-data.json`.

## Safety
No order endpoints, no automated orders, no production or live-account use. Practice feed prepared but not activated: no launcher, flag or HTTP route activates it.

## Next eligible steps (need owner authorization)
1. Owner Windows run: `SETUP-UNIFIED.bat` → `TEST-PHASE2.bat` → `START-PHASE2.bat`.
2. Separately authorized: add a practice activation control and run a supervised practice-data session with `.env` credentials.
3. Optional: add `fastapi` to requirements to repair three pre-existing collection errors.
