# Live First v1.3 — Market Replay and Blind Practice handoff

## Ownership and ancestry

Branch feat/live-first-market-replay, directly stacked on PR #30 at
9320da5d41639ceb98bbce4803a180807ad1cb1e (PR #29 ancestor
a073e8f6129ad65a2b887cbe2e44db41feb98882). PR #30 is still unmerged at
handoff; base the draft on feat/live-first-trading-journal. Master and
Trading Coach specifications, contracts, recorder and journal source and
handoffs, and PRs #25/#28 handoffs reviewed. #28 pinned compatibility uses
bd8106d8f66fdf4e1c55dc86564662b2a88f9bbf in a disposable checkout only.
Performance Analytics and existing dashboards remain untouched. Synthetic
only, no credentials, live persistence, orders, research or deployment.

## Python backend / dashboard adapter

Use the same open SessionStorage writer already owned by the local application.
Expose only detached projection responses to the future dashboard; do not
expose the storage, journal, raw event list, or unrestricted file access.
This is a Python backend, not a new HTTP service or React implementation.

    from src.session_storage import SessionStorage
    from src.market_replay import MarketReplay
    from src.blind_practice import BlindPractice

    with SessionStorage(private_directory) as store:
        sessions = MarketReplay.sessions(store)
        r = MarketReplay(store, session_id, start=utc_string)
        state = r.view()
        r.set_timeframe("5m")
        r.set_speed(10)
        r.play()
        state = r.advance(0.25)  # elapsed caller seconds, virtual historical time
        r.pause()
        state = r.step_event()
        state = r.step_candle()
        state = r.seek(utc_string, through_sequence=optional_sequence)
        r.reset()
        r.set_mode("guided")
        r.set_mode("review")
        result = r.review(reveal_future=True, reveal_actual=False)

The snippet uses caller-supplied session_id, UTC string and directory.
For a persisted practice attempt use BlindPractice(store, session_id, start=...,
slippage_ticks=1, max_fill_per_bar=100, commission_per_contract=None,
fee_per_contract=None). It provides the same playback controls and view,
reveal_analysis(), review(), plus:

    p.create_trade(direction="long", entry=20004, stop=19990, size=3,
                   targets=[(20010,1),(20020,2)], reasoning="my scenario")
    p.submit(size=3, kind="market", reasoning="entry rationale")
    p.step_candle()
    p.adjust_stop(19995, reasoning="management rationale")
    p.submit(size=1, exit=True, kind="limit", limit=20008)
    p.cancel(order_id)
    p.note("reflection", observations=["followed_plan"])
    p.set_mode("review")
    p.review(reveal_future=True)
    attempt_id = p.attempt_id

On reopening storage, BlindPractice(store, attempt_id=attempt_id) recovers the
last committed cursor, orders, stop, targets, decisions, ambiguity records and
journal link. Playback always restarts paused. Reopening fails if the pinned
recording event fingerprint changed. Use p.new_attempt(start=...) for a new
flat-to-flat practice trade; repeating a session is labelled repeated, not
unseen. There is no deletion or rewrite of previous attempts.

UI integration: use view() for each rendering, replace rather than append
chart and overlays after a seek; clear cached analysis on hidden/null; render
practice_read_only and null practice explicitly. Drive advance with a client
or server elapsed-time scheduler, not with execution from wall clock.
Keep API loopback-only and no-store; serialize commands per attempt on the
single owner. No raw storage or journal endpoint for blind clients. Reveal
analysis explicitly; expose review separately. Do not use live alert/entry
execution wiring. Provide chart gaps and provisional visual distinctions.

## Causal projection

Cursor is normalized UTC knowledge-availability plus storage event sequence,
not candle close, snapshot as_of or journal recorded_at. Session selection
pins one exact synthetic MNQ contract and one existing event stream. Use
SessionStorage.candles_at, latest_snapshot_at, snapshots_at, gaps_at and
events_at with both bounds. At the same timestamp step can expose first one
publication and then another; late corrections are visible only on publication.
All six timeframes are supported using recorded bars only. No invented bars,
interpolation, backdated completed HTF bars, resampling of missing HTF or
implicit fill of an exchange closure. Missing intervals and feed/recovery
markers are separate; missing does not assert market inactivity. Feed payload
text is suppressed in ordinary views, to avoid leaking producer notes/outcomes.
Session terminal is explicit end/rollover; exhausted capture is not proof of end.

Blind defaults to market-only; analysis and journal snapshot refs/confirmation
feedback withheld. Guided returns the original validated snapshot at cursor
(including structure, levels, FVG, liquidity, signed SNR, scenario checklists,
provenance, completed/provisional fields). No strategy recomputation. Manual
reveal and guided/review exposure mark subsequent decisions assisted; backward
seek clears manual reveal but not exposure history. Review is read-only:
explicit reveal_future returns labeled hindsight; actual legacy records are
queried only with explicit reveal_actual. Real actual journal execution
comparison cannot be exercised in this synthetic-only engine: actual journal
category rejects synthetic instruments; no real/provider data enabled. Replay
does not join actual journal records by guess or price touch. Original
recorded/manual-example/reconstructed provenance preserved; reconstructed
analysis is never associated as original decision-time journal evidence.

Ordinary backward seek withholds practice history/feedback while away from the
attempt frontier. Seeking forward to frontier restores it without re-executing
fills. Only forward movement beyond frontier can simulate new fills. Review
seeking beyond frontier or explicit outcome revelation permanently blocks new
decisions in that attempt; new attempt is separately identified and repeated.
This guards API responses, not a hostile local user reading SQLite or their own
memory. A repeated recording cannot establish genuinely blind performance.

## Conservative execution model

One flat-to-flat trade per attempt; no reversal or reopening a flat trade.
Journal category replay; actual and hypothetical never mutated. Original
plan, direction, initial stop, quantity, targets and reasoning immutable.
Submit market/limit entry or manual exit, cancel pending order, adjust stop,
scale in/out and partial fills. Targets specify price and quantity; target
quantities cannot exceed original planned size. Later scaling does not
automatically expand target sizes. Exit orders cannot exceed available open
position; competing opposite intents require cancellation. Orders do not
execute on existing or partially observed candles; only on newly completed
contiguous 1m bars whose open is at/after decision time and publication is
at their close. Higher timeframe and provisional bars never drive fills.
A correction or late prior candle never rewrites fill history.

- Market uses next eligible bar open plus adverse configured ticks. The
  modeled slippage price may lie outside recorded OHLC; not a quote or trade.
- Limits and targets require strict penetration, not a touch; no favorable
  price improvement. Queue, spread, depth and tick ordering unknown.
- Stops use stop or worse opening gap price, then adverse slippage. Cap
  quantity per bar by configured cap and reported volume; unknown volume means
  no confirmed fill. Cap is a conservative modeling assumption, not liquidity
  evidence. Partial protective stop remainder becomes unresolved.
- Pending orders processed in submission order; one bar volume cap shared
  between fills. Bracket targets sorted in direction of travel, quantities
  capped by open exposure. Simultaneous competing bracket/order interaction
  or a same-bar entry/bracket interaction blocks instead of inventing a path.
- Both stop and target touched: store stop-first candidate price/quantity as
  explicitly assumed and unresolved, NOT a confirmed simulated fill, never
  insert it in the journal or P&L. Preserve already committed simulated fills
  separately. No favorable target-first inference. Incomplete or missing
  base bars, late publications, detected feed/recorder gaps, and rollover
  while exposed halt execution. All feed/restart markers are conservatively
  treated as interruptions when orders/positions active.
- No automatic flatten at capture exhaustion; open exposure/orders remain
  incomplete. No broker or real order endpoints. No tick-level execution
  fidelity claim. Even a non-ambiguous simulated fill is a model outcome.
- Recognition timestamp is candle publication/close, not verified execution
  time; provenance includes bar bounds, order submission and decision ID,
  source event ID/sequence, timing model, execution assumption. Stop/target
  intrabar time is unknown. Market model timing is bar open.
- Commission and fees are per-contract explicit assumptions in USD, per-fill
  total passed to journal. Unknown components stay null; no free commissions
  implied. MNQ .25 ticks, $2/point. Journal FIFO computes gross/net realized,
  original planned risk, R, matched quantity and peak exposure. Open/unresolved
  remainder excluded from realized amounts. Decision comparisons include
  original snapshot reference, confirmation status and matching scenario
  direction at order submission, user reasoning and behavioral tags.
  Availability does not prove the user saw analysis. Longitudinal analytics,
  MFE/MAE, post-exit opportunity, scoring and coaching remain separate.

## Persistence and restart

Versioned append-only replay_checkpoints_v1 table in same SQLite DB, immutable
triggers and canonical digests. Cursor and journal writes commit in one
SessionStorage transaction; private pinned storage/journal seams avoid nested
transactions. No duplication into legacy practice_trade events. Stale
checkpoint handles reject writes. User-facing checkpoint state and journal
history survive clean reopen; WAL atomicity follows storage. No automatic
repair on integrity error. Assumes one serialized caller, not multiple
threads editing one attempt. Retain personal data outside repository.

## Windows / synthetic usage

PowerShell from an existing clone, Python 3.12:

    git fetch origin
    git switch feat/live-first-market-replay
    # If branch is not local, use git switch --track origin/feat/live-first-market-replay
    py -3.12 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe -m examples.live_first_market_replay
    .\.venv\Scripts\python.exe -m pytest -q tests/test_market_replay.py tests/test_trading_journal.py tests/test_session_storage.py tests/test_live_contracts.py
    .\.venv\Scripts\python.exe -m pip install playwright
    .\.venv\Scripts\python.exe -m pytest -q

Demonstration writes only a temporary synthetic database, exercises partial
entry, partial target exit, ambiguous stop/target, and recovery. Fixture prices
are fabricated test cases, not historical results or profitability evidence.

## CI evidence and limits

Corrected workflow checkpoint ce5b024f1af4989ac81ff22d4a4bcba12e9bdbd7,
[run 49343748882](https://github.com/jenozu/trade-alerts/actions/runs/49343748882):
Ubuntu focused 114 passed (28.20s), full 981 passed / 1 skipped / 968 warnings
(65.86s); Windows 57 passed (7.21s); pinned #28 43 passed / 40 warnings
(226.06s). Demo passed Linux/Windows. Prior runs 49343332789 and 49343581721
failed only pinned overlay setup because integration/examples/ was absent;
fixed via mkdir before copying. No runtime regression from that setup failure.
Final code includes additional review-seek hindsight protection and
pre-execution recovery-gap checking; final head requires fresh CI, do not
attribute prior results to it. See PR checks and run logs for final status.

Outstanding: actual comparison with authorized real journal/session links,
raw event completeness and exchange calendars, tick/queue fidelity, HTF
reconstruction from incomplete captures (intentionally absent), hard crash
injection during a practice transaction, actual user Windows smoke test,
large recording performance, HTTP/React replay wiring, shared runtime and
coach/analytics integration. No live/strategy/parity/profitability claims.
Keep PR draft/unmerged. Next: integrate a local replay dashboard adapter with
strict projection/reveal controls after dependency coordination and CI review.
