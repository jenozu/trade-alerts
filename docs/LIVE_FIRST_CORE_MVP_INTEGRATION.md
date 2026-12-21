# Core MVP integration checkpoint

Scope: combine PR #34 and PR #36, preserve all existing functionality, no main merge, no new advanced features. Prioritize reliable MNQ data, SNR and chart plotting. Audit PR #35 stays unchanged.

## Exact parents
- PR #34: 027108f2ab62acfc59a7cb6c97bf6b51968882ec
- PR #36: 1d59df3f5635d091669bb97f4d2d6b0c996bf195
- Common dependency PR #28: bd8106d8f66fdf4e1c55dc86564662b2a88f9bbf

21 non-overlapping PR #36 file changes retained by exact Git blob. Two conflicts resolved: dashboard/src/main.tsx retains workspace/practice/navigation/preferences/markers plus warmup/polling/scale; src/live_first_app.py retains workspace, isolated practice, synthetic recorder and workspace health plus rollover CLI, feed pump and diagnostics. Canonical recording bundle unchanged; real provider recording disabled. Retained previous publication during updating is context only; suppress actionable UI while updating.

Browser test-only changes: incorporate audit PR #35's proven fill-response/revision wait and exact gross/unknown-net oracle (F-021, run 49435409457). No accounting code or strategy changes. Original audit branch remains intact.

## Verification status
This is a candidate, not certified. Git tree/parent inspection verifies ancestry and unchanged blobs. Hosted CI must run full regression, focused runtime/storage/journal/workspace, frontend build and actual synthetic browser/restart; no real feed or credentials in CI. Windows local acceptance, live reconnection, repaired gap recovery, exchange-aligned SNR reference verification, canonical drawing lifecycle and P01 permission/compatibility remain open. Do not claim production readiness.

## Scope freeze
Defer advanced journal, replay, coach, analytics and alerts. No strategy policy change. Separate basic session-level readiness from strategy gating in a follow-up after verified baseline; require complete relevant session data and preserve fail-closed behaviour. Actual TopstepX drawing mutations remain blocked pending authorized compatibility. Existing live rollover record and closure file are time-limited; review before next expiry/holiday. No real provider retention.
