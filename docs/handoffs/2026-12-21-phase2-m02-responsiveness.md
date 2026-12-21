# Coordinator handoff: Phase 2 M02 responsiveness (2026-12-21)

Branch `phase2/shared-market-data-20261220`, PR69 (draft, do not merge).
Code commit `7b04d3e`, version `0.2.3-phase2`. Previous handoff:
`2026-12-21-phase2-security-holidays.md`. Evidence:
`docs/verification/2026-12-21-phase2-m02-responsiveness.json`.

## Owner's supervised test of 0.2.2 (commit 52b4a659)

Feed activated by the typed phrase at 12:21:45 ET. `practice-check.json` at
12:22:11 ET: PASS for feed (connected, streaming, 6900 completed minutes),
safety, M01 (SNR on all 6 timeframes), M02 and M04 (8 drawings), all with
`source=projectx-practice`. The owner then saw repeated `ConnectionAbortedError
[WinError 10053]` tracebacks and reported M02 problems.

What that check proved: ProjectX practice data reached all three modules.
It did **not** check price accuracy against a chart, and its M02 test only
required `fresh=True`, so it would have passed with no session levels.

Later read-only requests to the same running app showed M02 returning all four
windows `final` (previous day 09:30-16:00 ET 12-18, London, overnight,
premarket) with 8 levels. No wrong or missing level was found. The demonstrated
M02 problem is latency. The traceback's line (server.py:220) is shared by M01,
M02 and M04, so it does not identify which module's requests were abandoned.

## Root causes

1. About 3 s per request on 6,900 bars: M02 made 22,922 `validate_candle`
   calls (stored bars validated twice per view, M01 timeframes built for M02,
   then the level engine's own check).
2. The feed thread held the shared lock across `step()`, including websocket
   `recv` (5 s timeout) and REST history calls (which can sleep 60 s after a 429;
   that last case is from the code, not observed).
3. Overlapping requests each recalculated: six took 4-18 s.
4. A browser leaving a slow request caused a write error, which was treated as a
   calculation failure and answered with a second write (500), raising again.

No server or checker timeout was changed.

## Fix (7b04d3e)

- `src/live_projectx.py`: a stored bar is validated in full once, and again if
  the record changes; `view()` reads the store once; `ConnectionManager.lock`
  guards the candle store only.
- `unified/market_data.py`: the feed thread no longer holds the service lock
  around `step()`; M02/M04 apply the same base-gap rule without M01 aggregation;
  one calculation per module at a time, waiting requests share a newer one.
- `unified/server.py`: after a disconnect nothing more is written; calculation
  errors are handled apart from response errors and logged by exception type.
- `unified/practice_check.py`: M02 fails on missing history, lists each window,
  and every module reports its response time.

The level engine's independent bar validation and all gap rules are unchanged.

## Results

Local, on the committed code: security regression 175 passed, 1 skipped
(symlinks unavailable); `TEST-PHASE2.bat` 47 unittest OK and 109 pytest passed;
M05 monitor 2 OK; 34 tests passed with `websocket` blocked. 12 of the 13 new
tests failed before the fix; the thirteenth is a guard.

Offline, same 6,900 bars: M02 about 2.1 s to 0.65 s; `view()` under lock about
0.95 s to 0.12 s. **Not yet measured on real data with the fix.** Expect real
requests to be somewhat slower than offline while the feed is busy.

A local full-repository run was stopped on the owner's instruction before it
reported; it is not counted.

GitHub Actions on `7b04d3e`, state at 18:00 UTC:

| Run | Workflow | Result |
|---|---|---|
| 50861550160 | Phase 2 shared market data | success |
| 50861560794 | A06 synthetic security regression | success |
| 50861560832 | Verify signed Live First SNR (full regression, 30 min limit) | **PENDING** |
| 50861547606 | Verify Barchart repairs (full regression, dispatched, 15 min limit) | **PENDING** |

**Formal acceptance waits for review of both full-regression results.** The
documentation commit after `7b04d3e` uses `[skip ci]`, so it starts no new runs;
the app header shows that commit, with the same code as `7b04d3e`.

## Next supervised test

1. Close the old Trade Alerts window first. It runs the old code and holds the
   practice journal, so a new launch would refuse to start.
2. Start `START-PROJECTX-PRACTICE.bat`; the header must show `v0.2.3-phase2`.
3. Type `ACTIVATE-PROJECTX-PRACTICE-READ-ONLY`; press Enter at the holiday prompt
   (until 2026-12-24 13:15 ET).
4. Wait for PASS/FAIL. M02's line lists its four windows and a response time.
5. Open M02, compare the levels with a chart, then switch tabs quickly: no
   traceback should appear.

## Open

- Real-data confirmation of the fix, and M02 level accuracy against a chart.
- Earlier open items (CME holiday page, shortened-session policy, roll to
  MNQM27, `fastapi` test files, parent-branch security failures) are unchanged.
- Orders remain disabled. Nothing merged.
