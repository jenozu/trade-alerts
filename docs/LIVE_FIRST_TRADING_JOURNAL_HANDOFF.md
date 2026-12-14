# Live First v1.3 — Trading Journal handoff

## Scope and ancestry

Stacked on PR #29 verified head a073e8f6129ad65a2b887cbe2e44db41feb98882.
PRs #22/#23 merged; #24–29 drafts at audit. PR #28 pinned runtime
bd8106d8f66fdf4e1c55dc86564662b2a88f9bbf. No dependency was merged or changed.
Master, coach, shared contracts and #29 handoff reviewed. Synthetic fixtures
only; no provider credentials, market recording, order/account APIs, remote
deployment, profitability experiments or user history.

## Storage and backend

Use the SAME open SessionStorage object as the application/recorder.
TradingJournal(storage) adds versioned journal_schema, journal_trades,
journal_records and journal_execution_keys in its existing sessions.sqlite3.
DDL and writes use the recorder transaction, RLock, WAL, FULL synchronous and
single writer lock; no additional database or connection. Journal schema has
its own version 1, leaving recorder user_version=1 unchanged. Triggers prevent
ordinary update/delete/replace; canonical JSON/digest checks on reads. The
storage private transaction/connection seam is intentionally pinned to #29;
future storage refactors need compatibility checks. Existing DBs are extended
transactionally, no migration of existing market records. Backup after clean
shutdown or use SQLite backup API. No journal deletion/retention policy yet.

Journal-owned events are the authoritative execution ledger for new captures,
not duplicated into legacy SessionStorage manual_fill/practice_trade events.
Legacy events remain readable via trades_at but are NOT auto-imported; later
analytics must use journal.get/list/history, not count both streams. This also
permits personal execution recording without market-data retention permission
or an open recorder session. Journal snapshots are existing immutable
SessionStorage publications, never copied/reconstructed by the journal.

## API (Python)

    from src.session_storage import SessionStorage
    from src.trading_journal import TradingJournal
    from src.journal_csv import preview_csv, import_csv

    with SessionStorage(private_directory) as storage:
        journal = TradingJournal(storage)
        trade_id = journal.create(
            category="actual", instrument=validated_exact_mnq_metadata,
            direction="long", planned_at="2026-12-10T14:27:00Z",
            planned_entry=20000, planned_stop=19980, planned_quantity=4,
            planned_targets=[20030], setup="sweep_retest", reasoning="user text")
        fill_id = journal.add_fill(trade_id, side="buy", quantity=4,
            executed_at="2026-12-10T14:28:00Z", price=20000,
            commission=None, fees=None)
        journal.add_note(trade_id, text="user reflection",
            observations=["entered_without_confirmation"],
            attachments=["local/entry.png"])
        journal.add_stop(trade_id, changed_at="2026-12-10T14:29:00Z",
            stop=19990, reason="user reason")
        journal.associate(trade_id, decision_id=fill_id,
            decision_at="2026-12-10T14:28:00Z",
            session_id=original_session_id, snapshot_id=original_snapshot_id)
        trade = journal.get(trade_id)
        snapshot = journal.decision_snapshot(trade_id,fill_id)
        original_records = journal.history(trade_id)
        actual = journal.list(category="actual")

Example above is illustrative pseudocode with undefined caller-provided
metadata and IDs, not a real trade or a runnable script. Runnable synthetic
example: python -m examples.live_first_trading_journal (temporary database).

create accepts exact MNQ dated instrument contract metadata validated by the
shared validator; non-synthetic metadata must be verified by the caller.
Recorded source metadata can be supplied independently of market feed access.
Do not mark a real contract verified without trustworthy evidence. Continuous
symbols and NQ are rejected. Synthetic MNQ only allowed in hypothetical or replay
categories. Hypothetical cannot contain executions. Actual/replay must be
explicit; UI must never promote hypothetical to actual. Trade IDs, fill IDs
and append record IDs stable. Each flat-to-flat trade has one direction and
contract, no position reversal or reopening after flat. Multiple fills,
scale-ins and partial exits supported. Entry/exit time and price derived
solely from supplied fills; no price-touch inference.

Manual fill optional explicit fill_id makes retries idempotent for identical
execution economics. Correct with journal.correct_fill(trade_id,fill_id,
correction_reason="...",price=...) (same ID, immutable original and appended
replacement; validates effective sequence). Corrections reset decision
association conservatively; reassociate if justified. Notes append user text,
behavior tags, setup classification and local attachment paths. No file bytes
loaded or copied. Stop adjustments are explicitly supplied events, never
inferred. Original plan immutable. Exit reason is fill reason; leave unknown
if absent. Future dashboard can present record history and current projection.
No psychological inference or deterministic behavioral scoring in this version.

Every fill/stop/plan starts with decision analysis unavailable. Explicit
associate uses original session snapshot ID and user-supplied decision time
at/before the associated action. Both publication and recorder availability
must precede or equal the decision; shared snapshot digest verified. Exact
contract/rollover match, actual requires engine_recorded verified
non-synthetic provenance. Reconstructed snapshots always rejected for
decision-time associations; synthetic manual examples allowed only in
hypothetical/replay. Association is evidence of availability, NOT proof user
saw it. No nearest/latest fallback. decision_snapshot returns the full
immutable shared snapshot (six timeframes/SNR, preferred/alternative
scenarios, context, confirmation, zones, invalidation and targets).
get/history/list support optional recorded_at UTC cutoff to avoid exposing
late imports/corrections/notes at an earlier review cursor; no journal
historical replay UI here. Snapshot association is explicit, not inferred.

## Generic CSV

preview_csv(journal,trade_id,bytes,mapping=...,source=...,scope=...,
zone="America/New_York",side_mapping=...,timestamp_format=...,delimiter=",")
returns rows/status/errors with raw input and local provenance, without writes.
import_csv takes identical arguments, revalidates under transaction, all-or-none
for new rows. Header mapping is canonical field -> actual header name.
Required side,timestamp,price,quantity,contract; optional execution_id,
commission,fees,reason. One explicitly selected existing trade per batch;
CSV must contain only that trade's fills, in execution order, including
explicit row order for equal timestamps. No inferred grouping, reversal
splitting, order quantities or fabricated fills. Multiple partials retained.
UTF-8/BOM, configurable delimiter, ISO-8601 or explicit strptime format;
naive times require named timezone, ambiguous/nonexistent DST time rejected
rather than guessed. Offset-aware times normalized UTC. Explicit buy/sell
mapping; use actual fills not order summaries. Commission/fees per fill totals
USD, not per-contract fees. Unknown fee component remains null.

External IDs deduplicated by category + user-chosen stable source/scope + ID;
without external ID exact file SHA-256 and row number. Conflicting economics
requires correction; ambiguous cross-file/manual economic matches without
matching authoritative identities rejected rather than silently dropped.
Keep source/scope stable across repeated exports. No TopstepX format invented;
real sanitized export needed for a provider adapter and grouping rules.
Preview payload contains private raw CSV rows; never log or send externally.
Manual entries with distinct IDs cannot prove duplicate identity; review
ambiguous manual matches before import. Corrections do not change original
import keys. No partial batch commit on validation error.

## Deterministic metrics

Decimal arithmetic, MNQ $2/point and .25 tick validated, USD. FIFO matched
lots for partial realized gross P&L. Weighted all-entry/all-exit prices and
matched entry price separately; realized points = signed closed contract-points
/ closed quantity. Net realized only when all fees allocated to closed lots
are known; entry costs pro rata by closed lot quantity, exit costs actual.
Unknown commission or fee is null, explicit zero is known. Total execution
cost null until all supplied fills' costs known. No unrealized P&L.
Holding duration only when closed, first entry to final exit. Actual total
entry/exit, peak concurrent and open quantities separate. Gross initial
planned risk = original planned quantity * adverse stop distance * $2,
requires planned time, entry, stop, size and no declared post-entry plan.
Gross and net R use this fixed original planned risk, not adjusted stop.
Actual first fill and opening (entries before first exit) risk at original
stop provided when valid, distinct from peak risk or actual realized loss;
not actual working-order risk, because orders not observed. No fabricated
stop coverage or MFE/MAE, no longitudinal performance analytics.
Retrospective user-declared plan times not proof of a contemporaneously
recorded plan. Amount/price/ratio outputs decimal strings, no display rounding;
precision 34 for division. Display UI may round appropriately.

## Windows (PowerShell; repository root, existing Python 3.12 venv)

    python -m pip install -r requirements.txt
    python -m pytest -q tests/test_trading_journal.py tests/test_session_storage.py tests/test_live_contracts.py
    python -m pytest -q
    python -m examples.live_first_trading_journal

Use a private directory outside the repository for real journal/CSV/screenshots.
Do not enable provider retention or supply credentials. Never commit real
journal material, even if a file is not covered by .gitignore. No network
calls in either journal module. No final frontend or deployment.

## Verification and outstanding gates

Workflow verify-trading-journal.yml runs Ubuntu focused/full, Windows focused
and a disposable overlay of journal + recorder files onto pinned #28. Only
synthetic data. Evidence must be read from the new run; no successful CI
claim at initial commit. Prior #29 final CI success is not evidence for this
journal. Outstanding: real sanitized TopstepX format, multi-trade import
mapping/reconciliation UI, user Windows smoke test, actual metadata source
confirmation, migration of any legacy manual events, void/batch correction
policy, local privacy/retention/encryption choices, integrated dashboard,
coach and longitudinal analytics. Keep draft pending CI and review.
