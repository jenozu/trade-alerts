# Live First session storage handoff

## Scope and branch coordination

Base main ae3ef564782647f7c48d3584c61086041074a205 includes merged PRs #22/#23.
At audit, #24–#28 remained drafts against main. No pre-existing session storage
branch or implementation found. Existing production_logging.py writes redacted
JSONL, production_paths.py defines private raw/state paths, feature_cache.py and
Barchart tools use Parquet; none supplies a causal event ledger. PyArrow is
already in requirements.txt. No new dependencies.

Reviewed TradeBrain master LIVE_FIRST_SPEC and Trading Coach and Session Review,
the merged shared data contract, #26 analysis at 93843abc289332f9459093339adc43f315510aeb
and #28 application integration at bd8106d8f66fdf4e1c55dc86564662b2a88f9bbf.
No unmerged dependency is imported. #26 write_snapshot publishes immutable
canonical JSON plus latest pointer; this recorder consumes that same validated
snapshot, not a competing calculation or latest-file publisher. #28 Recorder
Protocol is publish(bundle)/close(); SessionStorage implements it structurally.
No change to either draft. #28 supplies only final published bundles with up to
240 bars per timeframe; capture of every raw receipt, feed interruption and
rollover requires the separate upstream event calls described below.

## Design / decisions

SQLite WAL, FULL synchronous, foreign keys, one process writer lock (Windows
msvcrt/POSIX flock), transactional writes and schema user_version=1. Immutable
canonical versioned JSON payloads live inside SQLite, hashed with shared digest;
events and snapshot publication are one transaction. SQL triggers prevent
ordinary UPDATE/DELETE of the ledger, including REPLACE on the recorder connection. SHA-256 detects corruption, not a hostile
actor capable of changing both bytes and hashes. Session metadata is immutable,
with explicit end and rollover records. A revision must extend the latest
snapshot at the same cutoff; candle revisions link the latest same-timeframe
bar event and never regress receipt or completion. Original snapshot IDs and
sequences are retained; recorder event sequence is independent.

Deviation: SQLite is authoritative for all candle revisions as well as snapshot
JSON, so a power failure cannot split a database commit from a Parquet rename.
Export immutable cutoff-scoped Parquet for larger analysis workloads; it is a
derived, rebuildable cache, not an input to causal replay. Every export preserves
canonical candle JSON, original source/timestamps, event ID/sequence and revision
parent, plus typed OHLCV. No automatic compaction/deletion or retention period
selected. Profile disk growth and latency in approved shadow sessions before
considering Parquet-first partitioning. SQLite can hold substantial histories;
this implementation has not been load-tested.

Availability indexes use fixed-width normalized UTC, original payload retains
original timestamp spelling. Candle replay gates both receipt and event
availability. Bundle-only capture first makes its candles visible at publication
rather than backdating to source receipt; earlier direct capture uses actual
availability. Same timestamp can be stepped by event sequence. Later corrections
never replace previous bytes. Snapshot provenance distinguishes manual examples,
recorded and reconstructed; a session cannot change dataset/origin. Keep
reconstructed data in separate sessions; non-synthetic analysis event origins must
match the session's recorded/reconstructed provenance. No fabricated candles or inferred fills.

## Windows local usage (synthetic only)

From the repository root in PowerShell, with an existing Python 3.11+ venv:
```powershell
python -m pip install -r requirements.txt
python -m pytest -q tests/test_session_storage.py tests/test_live_contracts.py
python -m pytest -q
python -m examples.live_first_session_storage
```

Default private directory data/session-recordings/; prefer a directory outside
the repository for personal recordings. Do not copy the live DB alone while
WAL is active; stop the writer or use SQLite backup API. Keep DB/WAL/SHM,
Parquet, locks and personal notes local. No API credentials, network or orders.
No real provider persistence by default: non-synthetic metadata must be verified
and an explicit local retention approval reference supplied. This flag is a
technical gate, not proof of permission; leave unset until written ProjectX/
exchange retention, usage, derived data, duration and deletion rights are reviewed.
No real data may be used in CI. Fabricated provider-shaped metadata in tests
exercises the gate and actual/practice separation only. No provider access.

## API / integration contract

- SessionStorage(directory) is a context manager. publish(bundle) accepts #28
  snapshot, candles by timeframe, provisional_snr, snr_alignment and processing_ms.
  It records all supplied candles and the exact original snapshot, plus bundle
  membership and supplemental fields. Repeated identical IDs/content are no-ops;
  conflicts raise. append_snapshot(snapshot,event=None) stores snapshot and
  its publication event atomically; standalone snapshot embedded candles remain
  in JSON unless separately captured. Direct append_candle requires an explicitly
  opened session; start_session(session_id,instrument,trading_date,available_at_utc,
  analysis_origin=...,dataset_id=...) must match eventual snapshot provenance.
- append_event(shared_event) retains original event IDs/sequences; when mixing
  generated events with producer events obtain recovery_state().last_event_sequence
  under the single-producer coordination policy. Shared event kinds cover feed,
  observations, journal notes, rollover, restart, practice trades, manual fills
  and coach review. Candle revisions require related_event_id to latest bar;
  snapshot/revision events go through append_snapshot or publish. Do not infer
  lifecycle events from price; engine snapshots preserve all delivered structure,
  FVG, liquidity and confirmation fields. Feed owner must explicitly emit gap,
  recovery and quality messages; record_gap(session_id,start_utc=...,detected_utc=...,
  reason=...) writes a deduplicated shared feed event. Rollover closes prior stream; start another
  session with new contract metadata. end_session records explicit terminal
  observation; normal recorder close does not end a trading session.
- events_at/session snapshots_at/latest_snapshot_at/candles_at/bundle_at all
  require UTC cutoff and optional through_sequence. sessions_at lists only
  sessions opened by that cutoff. candles_at(revisions=True) yields event envelopes,
  otherwise latest visible candle per bar. Never use the latest current projection
  for historical replay. Blind replay UI must withhold analysis and future outcomes
  until reveal; it is not built here.
- Journal uses explicit manual_fill vs practice_trade; trade ID and optional
  fill ID retained and checked in session; plan references must exist by execution
  time. Actual fills cannot link reconstructed snapshots as decision-time plans. trades_at(practice=True/False) deliberately separates. Journal notes
  may reference events/trades. CSV reconciliation, account import and global
  fill identity across separate sessions are future work.
- Coach uses snapshots_at and events_at at decision-time cutoffs, evidence IDs
  resolved in same session, and separate post-session reveal. Analytics use
  trades_at and cutoff-specific candles or Parquet; no P&L/MFE/MAE calculation here.
  Live dashboard uses bundle_at or latest_snapshot_at; never suppress stale
  warnings or reinterpret hypothetical setups as executions.
- A storage exception rolls back the whole bundle and propagates; orchestrator
  #28 currently treats publish failure as analysis/input rejection and blocks
  publication. This is explicit fail-closed, but integration owner should
  isolate recorder health from live strategy state, surface recording failures
  and retry immutable IDs only when known, with bounded queue/latency if needed.
  Do not silently continue claiming a complete recording after failure.

## Recovery / migration

SQLite recovers committed WAL transactions; uncommitted transactions disappear.
Active-session markers survive unclean exit and generate a separate durable
gap record on reopening (even if only the session boundary committed). Newly
appended events cannot predate the detected interruption; retries of original
identical IDs remain idempotent. gaps_at gates detection time and optional sequence;
recovery_state reports committed last event and latest digest-checked snapshot
reference. No inferred missing bars. A gap indicates uncertain interval after
last committed event, not proof that the feed lost data. Clean shutdown has no
automatic gap; caller must report any offline feed interval before resuming.
A crash before the first transaction commits leaves no session or active marker;
this cannot identify a session that never durably existed.
Recovery timestamp defaults to real UTC; injected timestamp is for synthetic
tests. No automatic restoration of engine internal state or scenario progression.
If invalid digest or schema, fail closed; no silent deletion or rewrite.
After restart #28 generates new dataset/session; do not force old engine IDs.
For an intentional same-stream continuation the producer must coordinate IDs,
cutoffs, and sequences. v1 only; reject unknown future/unversioned populated DB.
Future migration: offline backup including WAL, transactional forward migration,
preserve original JSON/digests/IDs, validate references and no-lookahead, bump
user_version only on commit. No destructive auto-migration.

## Validation / outstanding

Synthetic tests cover initialization, lock, rollback, hard process exit, reopen,
revisions, cutoff/sequence, digest, duplication, rollover, missing-data handling,
actual/practice separation, shared validators and Parquet roundtrip. GitHub Actions
runs focused contracts/storage, full main-based suite on pinned Ubuntu 22.04,
and focused Windows 2022. Main does not contain the integrated draft. A separate CI job overlays only
storage files into a disposable checkout of pinned #28 bd8106d8f66fdf4e1c55dc86564662b2a88f9bbf,
exercising the actual Orchestrator recorder seam and existing runtime suite.
It neither merges drafts nor changes PR #28. Full cross-component integrated
repository regression remains a coordination milestone. No
Playwright browser needed for storage. Local clone unavailable due DNS in agent
environment; results must be verified from actual CI. No live data, local user
machine, performance or retention validation. Open: capture complete warmup and
raw feed events upstream; gap detection for clean downtime; async integration
and latency; private storage permissions/encryption/retention operational policy;
Windows user smoke test; blind replay UI/journal/coach/performance analytics.
