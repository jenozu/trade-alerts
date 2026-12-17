"""Local, append-only Live First recorder. No trading calculations or provider calls."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from threading import RLock
from uuid import uuid4

from .live_contracts import (
    CONTRACT_TYPE, SCHEMA_VERSION, TIMEFRAMES, canonical_bytes, digest,
    same_metadata, source_namespace, utc, validate_candle,
    validate_event_sequence, validate_instrument, validate_record_event,
    validate_snapshot, validate_snapshot_sequence, validate_snr,
)
from . import live_contracts as _contracts

# Read-only acceptance of UTC-aligned 4h records written before CME session
# alignment. Contracts that predate session alignment have no such scope because
# they accept those records natively (the pinned-application CI job runs this
# recorder against them). Without the scope, verify() validates with the
# contracts present, never more leniently than they do.
legacy_utc_4h_records = getattr(_contracts, "legacy_utc_4h_records", nullcontext)

SCHEMA = 1
DEFAULT_DIRECTORY = Path("data/session-recordings")


class RecordingError(RuntimeError):
    """Storage unavailable or inconsistent; never change engine strategy state."""


def stamp(value):
    # Fixed width UTC representation for chronological SQLite comparisons.
    return utc(value, "storage timestamp").isoformat(timespec="microseconds")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def check(ok, message):
    if not ok:
        raise RecordingError(message)


def decode(row):
    value = json.loads(row["payload"])
    check(canonical_bytes(value) == row["payload"] and digest(value) == row["digest"],
          "record integrity mismatch")
    return value


class SessionStorage:
    """One local writer per database; thread-safe methods; explicit historical cutoffs.

    Non-synthetic sources fail closed unless a local retention approval reference is
    supplied. The caller is responsible for actual permission and trustworthy source labels.
    """

    def __init__(self, directory=DEFAULT_DIRECTORY, *, retention_approval=None,
                 recovery_at_utc=None):
        self.directory = Path(directory)
        self.approval = retention_approval
        if retention_approval is not None:
            check(isinstance(retention_approval, str) and bool(retention_approval.strip()),
                  "explicit local retention approval reference required")
        self.directory.mkdir(parents=True, exist_ok=True)
        self._mutex = RLock()
        self._lock = (self.directory / "writer.lock").open("a+b")
        self._db = None
        self._closed = False
        try:
            self._acquire_lock()
            self._db = sqlite3.connect(self.directory / "sessions.sqlite3",
                                       isolation_level=None, check_same_thread=False)
            self._db.row_factory = sqlite3.Row
            self._db.execute("PRAGMA foreign_keys=ON")
            self._db.execute("PRAGMA recursive_triggers=ON")
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
            self._db.execute("PRAGMA busy_timeout=5000")
            self._initialize()
            self._recover(recovery_at_utc or now())
        except BaseException:
            if self._db is not None:
                self._db.close()
            self._lock.close()
            raise

    def _acquire_lock(self):
        self._lock.seek(0, os.SEEK_END)
        if not self._lock.tell():
            self._lock.write(b"0")
            self._lock.flush()
        self._lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self._lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RecordingError("another recorder owns this directory") from exc

    def _initialize(self):
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            check(not self._db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchone(),
                  "unversioned database; refusing destructive migration")
            schema = Path(__file__).with_name("session_storage_v1.sql").read_text(encoding="utf-8")
            # executescript normally commits first; explicitly bracket DDL in script.
            triggers = ""
            for table in ("sessions", "snapshots", "events", "candles", "fills",
                          "bundle_extras", "gaps", "session_ends"):
                for op in ("UPDATE", "DELETE"):
                    triggers += (f"CREATE TRIGGER immutable_{table}_{op.lower()} BEFORE {op} ON {table} "
                                 "BEGIN SELECT RAISE(ABORT,'immutable ledger'); END;\n")
            self._db.executescript("BEGIN IMMEDIATE;\n" + schema + triggers +
                                   "PRAGMA user_version=1;\nCOMMIT;")
        else:
            check(version == SCHEMA, "unsupported storage version; migrate a backup explicitly")
        check(self._db.execute("PRAGMA quick_check").fetchone()[0] == "ok", "database check failed")
        check(not self._db.execute("PRAGMA foreign_key_check").fetchone(), "broken references")

    @contextmanager
    def _transaction(self):
        with self._mutex:
            check(not self._closed, "recorder closed")
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield
                self._db.execute("COMMIT")
            except BaseException:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise

    def _one(self, sql, args=()):
        return self._db.execute(sql, args).fetchone()

    def _recover(self, detected):
        detected = stamp(detected)
        with self._transaction():
            for row in self._db.execute("SELECT session_id FROM active_sessions").fetchall():
                sid = row["session_id"]
                event = self._last_event(sid)
                last_known = event["available"] if event else self._session(sid)["opened_at"]
                self._db.execute(
                    "INSERT INTO gaps(session_id,after_sequence,last_known,detected,reason) VALUES(?,?,?,?,?)",
                    (sid, event["sequence"] if event else 0, last_known, max(detected,last_known),
                     "unclean_recorder_shutdown"))
            self._db.execute("DELETE FROM active_sessions")

    def _allowed(self, instrument):
        inst = validate_instrument(instrument)
        check(source_namespace(inst) == "synthetic" or
              (self.approval is not None and inst["metadata_verified"]),
              "non-synthetic recording disabled without verified metadata and retention approval")
        return inst

    def _session(self, sid):
        row = self._one("SELECT * FROM sessions WHERE session_id=?", (sid,))
        check(row is not None, "unknown session")
        return row

    def _ensure_session(self, sid, inst, date, at, origin=None, dataset=None):
        inst = self._allowed(inst)
        check(isinstance(sid,str) and bool(sid.strip()), "session ID required")
        check((origin is None and dataset is None) or
              (origin in ("manual_example","engine_recorded","engine_reconstructed") and
               isinstance(dataset,str) and bool(dataset.strip())), "invalid session analysis provenance")
        check(origin != "manual_example" or source_namespace(inst)=="synthetic",
              "manual examples require synthetic source")
        from datetime import date as date_type
        check(date_type.fromisoformat(date).isoformat() == date, "invalid trading date")
        row = self._one("SELECT * FROM sessions WHERE session_id=?", (sid,))
        if row:
            check(same_metadata(json.loads(row["instrument"]),inst) and row["trading_date"] == date,
                  "session/contract mismatch")
            check(row["analysis_origin"] == origin and row["dataset_id"] == dataset,
                  "analysis origin/dataset changed; start a separate session")
        else:
            self._db.execute("INSERT INTO sessions VALUES(?,?,?,?,?,?)",
                             (sid,canonical_bytes(inst),date,stamp(at),origin,dataset))
            self._touch(sid)
        return inst

    def start_session(self, session_id, instrument, trading_date, available_at_utc,
                      *, analysis_origin=None, dataset_id=None):
        """Explicit session boundary for event-first producers; snapshots can also open sessions."""
        with self._transaction():
            existing = self._one("SELECT opened_at FROM sessions WHERE session_id=?", (session_id,))
            self._ensure_session(session_id,instrument,trading_date,available_at_utc,
                                 analysis_origin,dataset_id)
            check(existing is None or existing["opened_at"] == stamp(available_at_utc),
                  "conflicting explicit session boundary")

    def _last_event(self, sid):
        return self._one("SELECT * FROM events WHERE session_id=? ORDER BY sequence DESC LIMIT 1", (sid,))

    def _last_snapshot(self, sid):
        return self._one("SELECT * FROM snapshots WHERE session_id=? ORDER BY sequence DESC LIMIT 1", (sid,))

    def _touch(self, sid):
        self._db.execute("INSERT OR IGNORE INTO active_sessions VALUES(?)", (sid,))

    def _snapshot_ref(self, sid, ref, at):
        row = self._one(
            "SELECT s.* FROM snapshots s JOIN events e ON e.snapshot_id=s.snapshot_id "
            "AND e.kind IN ('snapshot','revision') WHERE s.snapshot_id=? AND s.session_id=? "
            "AND s.published<=? AND e.available<=?", (ref,sid,stamp(at),stamp(at)))
        check(row is not None, "missing or future snapshot reference")
        return decode(row)

    def _related(self, sid, ref, at):
        row = self._one("SELECT * FROM events WHERE event_id=? AND session_id=? AND available<=?",
                        (ref,sid,stamp(at)))
        check(row is not None, "missing or future event reference")
        return decode(row)

    def _make_event(self, sid, inst, kind, at, details, *, event_id=None,
                    occurred=None, snapshot_id=None, related=None, origin=None):
        last = self._last_event(sid)
        default_origin = ("synthetic" if source_namespace(inst)=="synthetic" else
                          "reconstructed" if self._session(sid)["analysis_origin"]=="engine_reconstructed"
                          else "recorded")
        return dict(contract_type=CONTRACT_TYPE,schema_version=SCHEMA_VERSION,
                    event_id=event_id or "event:"+uuid4().hex,session_id=sid,
                    sequence=1 if last is None else last["sequence"]+1,kind=kind,
                    occurred_at_utc=occurred or at,available_at_utc=at,instrument=inst,
                    origin=origin or default_origin,
                    snapshot_id=snapshot_id,related_event_id=related,trade_id=None,details=details)

    def _append_event(self, event, *, publishing=None):
        sid = event["session_id"]
        session = self._session(sid)
        inst = self._allowed(json.loads(session["instrument"]))
        e = validate_record_event(event,inst)
        self._allowed(e["instrument"])
        h = digest(e)
        existing = self._one("SELECT * FROM events WHERE event_id=?", (e["event_id"],))
        if existing:
            check(decode(existing) == e and existing["digest"] == h, "conflicting event ID")
            return e["event_id"]
        at, kind, detail = stamp(e["available_at_utc"]),e["kind"],e["details"]
        if (source_namespace(inst)!="synthetic" and
                session["analysis_origin"] in ("engine_recorded","engine_reconstructed") and
                kind in ("candle","snapshot","revision","feed","observation","restart","rollover")):
            expected = "recorded" if session["analysis_origin"]=="engine_recorded" else "reconstructed"
            check(e["origin"]==expected, "recorded/reconstructed event origin mismatch")
        check(at >= session["opened_at"], "event before session recording boundary")
        gap = self._one("SELECT max(detected) AS detected FROM gaps WHERE session_id=?", (sid,))
        check(gap["detected"] is None or at >= gap["detected"],
              "event availability predates detected recording interruption")
        check(not self._one("SELECT 1 FROM session_ends WHERE session_id=?", (sid,)),
              "session closed")
        last = self._last_event(sid)
        if last:
            check(e["sequence"] > last["sequence"] and at >= last["available"],
                  "nonmonotonic event sequence or availability")
        if e["related_event_id"] is not None:
            related = self._related(sid,e["related_event_id"],at)
            if e["trade_id"] and related["trade_id"]:
                check(e["trade_id"] == related["trade_id"], "unrelated trade reference")
                if kind in ("manual_fill","practice_trade"):
                    check(related["kind"] not in ("manual_fill","practice_trade") or
                          kind == related["kind"], "actual/practice reference mismatch")
        if e["snapshot_id"] is not None and kind not in ("snapshot","revision"):
            ref_at = e["occurred_at_utc"] if kind in ("manual_fill","practice_trade") else at
            plan = self._snapshot_ref(sid,e["snapshot_id"],ref_at)
            if kind=="manual_fill":
                check(plan["provenance"]["analysis_origin"]=="engine_recorded",
                      "actual decision-time plan cannot be reconstructed")
        if kind in ("snapshot","revision"):
            check(publishing is not None and e["snapshot_id"] == publishing["snapshot_id"],
                  "publish snapshots and events atomically")
            check(detail["snapshot_digest"] == digest(publishing) and
                  kind == ("revision" if publishing["revision"] else "snapshot") and
                  at >= stamp(publishing["analysis_at_utc"]), "snapshot event mismatch")
        if kind == "restart":
            s = self._snapshot_ref(sid,detail["last_snapshot_id"],at)
            latest = self._last_snapshot(sid)
            check(s["sequence"] == detail["last_snapshot_sequence"] and
                  s["snapshot_id"] == latest["snapshot_id"], "incorrect restart checkpoint")
        if kind == "coach_review":
            for ref in detail["evidence_snapshot_ids"]:
                self._snapshot_ref(sid,ref,at)
            for ref in detail["evidence_event_ids"]:
                self._related(sid,ref,at)
        if kind in ("manual_fill","practice_trade"):
            if detail.get("plan_snapshot_id"):
                plan = self._snapshot_ref(sid,detail["plan_snapshot_id"],e["occurred_at_utc"])
                if kind=="manual_fill":
                    check(plan["provenance"]["analysis_origin"]=="engine_recorded",
                          "actual decision-time plan cannot be reconstructed")
            other = "practice_trade" if kind=="manual_fill" else "manual_fill"
            check(not self._one("SELECT 1 FROM events WHERE session_id=? AND trade_id=? AND kind=?",
                                (sid,e["trade_id"],other)), "trade ID crosses actual/practice streams")
            if detail.get("fill_id"):
                check(not self._one("SELECT 1 FROM fills WHERE session_id=? AND kind=? AND fill_id=?",
                                    (sid,kind,detail["fill_id"])), "duplicate fill ID")
        candle = None
        if kind == "candle":
            candle = detail["candle"]
            self._allowed(candle["instrument"])
            prior = self._one(
                "SELECT c.*,e.sequence FROM candles c JOIN events e USING(event_id) "
                "WHERE c.session_id=? AND c.timeframe=? AND c.bar_open=? ORDER BY e.sequence DESC LIMIT 1",
                (sid,candle["timeframe"],stamp(candle["open_utc"])))
            check(not self._one("SELECT 1 FROM candles WHERE session_id=? AND digest=?",
                                (sid,digest(candle))), "duplicate candle payload")
            if prior:
                check(e["related_event_id"] == prior["event_id"] and
                      stamp(candle["received_at_utc"]) >= prior["receipt"] and
                      (not prior["completed"] or candle["completed"]),
                      "candle revision must link latest version without regressing completion/receipt")
            else:
                check(e["related_event_id"] is None, "initial candle cannot revise an unrelated event")
        if kind == "rollover":
            self._allowed(detail["next_instrument"])
        self._db.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                         (e["event_id"],sid,e["sequence"],kind,at,stamp(e["occurred_at_utc"]),
                          e["origin"],e["snapshot_id"],e["related_event_id"],e["trade_id"],
                          canonical_bytes(e),h))
        if candle is not None:
            self._db.execute("INSERT INTO candles VALUES(?,?,?,?,?,?,?)",
                             (e["event_id"],sid,candle["timeframe"],stamp(candle["open_utc"]),
                              int(candle["completed"]),stamp(candle["received_at_utc"]),digest(candle)))
        if kind in ("manual_fill","practice_trade") and detail.get("fill_id"):
            self._db.execute("INSERT INTO fills VALUES(?,?,?,?)",
                             (sid,kind,detail["fill_id"],e["event_id"]))
        self._touch(sid)
        if kind == "rollover":
            self._db.execute("INSERT INTO session_ends VALUES(?,?)",(sid,e["event_id"]))
            self._db.execute("DELETE FROM active_sessions WHERE session_id=?", (sid,))
        return e["event_id"]

    def append_event(self, event):
        """Append a shared recording event; producer IDs and sequences are retained."""
        with self._transaction():
            return self._append_event(event)

    def _append_candle(self, sid, candle, at):
        session = self._session(sid)
        inst = json.loads(session["instrument"])
        c = validate_candle(candle,inst,at)
        h = digest(c)
        old = self._one("SELECT event_id FROM candles WHERE session_id=? AND digest=?", (sid,h))
        if old:
            self._related(sid,old["event_id"],at)
            return old["event_id"]
        prior = self._one(
            "SELECT c.event_id FROM candles c JOIN events e USING(event_id) "
            "WHERE c.session_id=? AND c.timeframe=? AND c.bar_open=? ORDER BY e.sequence DESC LIMIT 1",
            (sid,c["timeframe"],stamp(c["open_utc"])))
        e = self._make_event(sid,inst,"candle",at,{"candle":c},
                             event_id="candle:"+digest([sid,h]),
                             occurred=c["available_at_utc"],
                             related=prior["event_id"] if prior else None)
        return self._append_event(e)

    def append_candle(self, session_id, candle, *, available_at_utc):
        """Direct feed recording, independent of snapshot publication."""
        with self._transaction():
            return self._append_candle(session_id,candle,available_at_utc)

    def _prepare_snapshot(self, snapshot, opened_at=None):
        s = validate_snapshot(snapshot)
        prov = s["provenance"]
        self._ensure_session(s["session_id"],s["instrument"],s["session_et"]["trading_date"],
                             opened_at or s["analysis_at_utc"],prov["analysis_origin"],prov["dataset_id"])
        return s

    def _append_snapshot(self, s, event=None):
        sid, ref = s["session_id"],s["snapshot_id"]
        if event is not None:
            event = validate_record_event(event,s["instrument"])
            check(event["session_id"]==sid and event["snapshot_id"]==ref and
                  event["kind"]==("revision" if s["revision"] else "snapshot") and
                  event["details"]["snapshot_digest"]==digest(s) and
                  stamp(event["available_at_utc"])>=stamp(s["analysis_at_utc"]),
                  "snapshot event mismatch")
        old = self._one("SELECT * FROM snapshots WHERE snapshot_id=?", (ref,))
        if old:
            check(decode(old) == s and old["digest"] == digest(s), "conflicting snapshot ID")
            if event is not None:
                published = self._one("SELECT * FROM events WHERE snapshot_id=? AND kind IN ('snapshot','revision')",
                                      (ref,))
                check(published is not None and decode(published)==event,
                      "conflicting snapshot publication event")
            return ref
        prev = self._last_snapshot(sid)
        if prev:
            previous = decode(prev)
            check(s["sequence"] > prev["sequence"] and stamp(s["analysis_at_utc"]) >= prev["published"]
                  and stamp(s["as_of_utc"]) >= prev["as_of"], "nonmonotonic snapshot")
            if s["revision"]:
                check(s["supersedes_id"] == prev["snapshot_id"] and
                      s["revision"] == prev["revision"]+1 and s["as_of_utc"] == previous["as_of_utc"],
                      "snapshot revision must extend latest cutoff without forks")
        else:
            check(s["revision"] == 0, "missing revision parent")
        self._db.execute("INSERT INTO snapshots VALUES(?,?,?,?,?,?,?,?,?)",
                         (ref,sid,s["sequence"],stamp(s["as_of_utc"]),stamp(s["analysis_at_utc"]),
                          s["revision"],s["supersedes_id"],canonical_bytes(s),digest(s)))
        e = event if event is not None else self._make_event(
            sid,s["instrument"],"revision" if s["revision"] else "snapshot",s["analysis_at_utc"],
            {"snapshot_digest":digest(s)},event_id="snapshot:"+digest(ref),
            occurred=s["as_of_utc"],snapshot_id=ref,
            origin=("reconstructed" if source_namespace(s["instrument"])!="synthetic" and
                    s["provenance"]["analysis_origin"]=="engine_reconstructed" else None))
        check(e["session_id"] == sid, "snapshot event session mismatch")
        self._append_event(e,publishing=s)
        check(self._one("SELECT 1 FROM events WHERE snapshot_id=? AND kind IN ('snapshot','revision')",
                        (ref,)), "snapshot publication missing")
        return ref

    def append_snapshot(self, snapshot, event=None):
        """Canonical immutable snapshot and publication event in a single transaction."""
        with self._transaction():
            s = self._prepare_snapshot(snapshot,event["available_at_utc"] if event else None)
            return self._append_snapshot(s,event)

    def publish(self, bundle):
        """PR #28 Recorder protocol. Only records the published, validated bundle.
        
        All bundle candles become replay-visible at publication (or earlier if separately
        captured by append_candle); never retroactively insert them at bar-close time.
        """
        with self._transaction():
            s = self._prepare_snapshot(bundle["snapshot"])
            sid,ref,at = s["session_id"],s["snapshot_id"],s["analysis_at_utc"]
            allowed = {"snapshot","candles","provisional_snr","snr_alignment","processing_ms"}
            check(set(bundle) <= allowed, "unknown publication bundle field")
            frames = bundle.get("candles",{})
            check(set(frames) <= set(TIMEFRAMES), "unknown candle timeframe")
            # Preserve exact ordered candle membership, not a reconstructed projection.
            ids = {}
            for tf, candles in frames.items():
                ids[tf] = []
                for candle in candles:
                    c = validate_candle(candle,s["instrument"],s["as_of_utc"])
                    check(c["timeframe"] == tf, "bundle timeframe mismatch")
                    ids[tf].append(self._append_candle(sid,c,at))
            for key in ("last_completed_candle","provisional_candle"):
                if s[key] is not None:
                    self._append_candle(sid,s[key],at)
            provisional = bundle.get("provisional_snr",{})
            check(set(provisional) <= set(TIMEFRAMES), "unknown SNR timeframe")
            for tf,value in provisional.items():
                if value is not None:
                    validate_snr(value,s["as_of_utc"])
                    check(value["timeframe"]==tf and value["completed"] is not True,
                          "provisional SNR mismatch")
            alignment = bundle.get("snr_alignment")
            check(alignment is None or alignment in ("mixed","aligned_bullish","partial_bullish",
                  "aligned_bearish","partial_bearish","neutral","unavailable","partial_neutral"),
                  "unknown SNR alignment")
            if "processing_ms" in bundle:
                check(type(bundle["processing_ms"]) in (int,float) and bundle["processing_ms"] >= 0,
                      "invalid processing duration")
            extras = {k:v for k,v in bundle.items() if k not in ("snapshot","candles")}
            extras["candle_event_ids"] = ids
            raw = canonical_bytes(extras)
            old = self._one("SELECT * FROM bundle_extras WHERE snapshot_id=?", (ref,))
            if old:
                check(decode(old) == extras and old["payload"] == raw, "conflicting bundle ID")
            else:
                check(not self._one("SELECT 1 FROM snapshots WHERE snapshot_id=?", (ref,)),
                      "cannot add later extras to an existing immutable snapshot")
            self._append_snapshot(s)
            if old is None:
                self._db.execute("INSERT INTO bundle_extras VALUES(?,?,?)",(ref,raw,digest(extras)))

    def record_gap(self, session_id, *, start_utc, detected_utc, reason):
        """Explicit producer-reported uncertain interval; never fabricate missing bars."""
        start, detected = stamp(start_utc), stamp(detected_utc)
        check(start <= detected and isinstance(reason,str) and bool(reason.strip()),
              "invalid recording gap")
        with self._transaction():
            session = self._session(session_id)
            ref = "gap:"+digest([session_id,start,detected,reason])
            existing = self._one("SELECT * FROM events WHERE event_id=?", (ref,))
            message = canonical_bytes(dict(type="recording_gap",start_utc=start,
                                      detected_utc=detected,reason=reason)).decode()
            if existing:
                old = decode(existing)
                check(old["session_id"]==session_id and old["kind"]=="feed" and
                      old["details"]=={"message":message}, "conflicting gap event ID")
                return ref
            e = self._make_event(session_id,json.loads(session["instrument"]),"feed",detected,
                                 {"message":message},event_id=ref,occurred=start)
            return self._append_event(e)

    def end_session(self, session_id, available_at_utc):
        """Explicit terminal boundary; a recorder close is not a trading-session end."""
        with self._transaction():
            session = self._session(session_id)
            existing = self._one("SELECT event_id FROM session_ends WHERE session_id=?", (session_id,))
            if existing:
                return existing["event_id"]
            event = self._make_event(session_id,json.loads(session["instrument"]),"observation",
                                     available_at_utc,{"message":"session_end"},
                                     event_id="session-end:"+digest(session_id))
            ref = self._append_event(event)
            self._db.execute("INSERT INTO session_ends VALUES(?,?)",(session_id,ref))
            self._db.execute("DELETE FROM active_sessions WHERE session_id=?", (session_id,))
            return ref

    def sessions_at(self, cutoff_utc):
        """Session index without future end/rollover information."""
        with self._mutex:
            rows = self._db.execute("SELECT * FROM sessions WHERE opened_at<=? ORDER BY opened_at,session_id",
                                    (stamp(cutoff_utc),)).fetchall()
            return [dict(session_id=r["session_id"],instrument=json.loads(r["instrument"]),
                         trading_date=r["trading_date"],opened_at=r["opened_at"],
                         analysis_origin=r["analysis_origin"],dataset_id=r["dataset_id"]) for r in rows]

    def events_at(self, session_id, cutoff_utc, *, through_sequence=None, kinds=None):
        """Ordered knowledge-visible events. No outcome, indicator or fill inference."""
        with self._mutex:
            self._session(session_id)
            sql = "SELECT * FROM events WHERE session_id=? AND available<=?"
            args = [session_id,stamp(cutoff_utc)]
            if through_sequence is not None:
                sql += " AND sequence<=?"
                args.append(through_sequence)
            sql += " ORDER BY sequence"
            return [decode(r) for r in self._db.execute(sql,args)
                    if kinds is None or r["kind"] in kinds]

    def snapshots_at(self, session_id, cutoff_utc, *, through_sequence=None):
        with self._mutex:
            events = self.events_at(session_id,cutoff_utc,through_sequence=through_sequence,
                                    kinds=("snapshot","revision"))
            result = []
            for e in events:
                s = self._snapshot_ref(session_id,e["snapshot_id"],cutoff_utc)
                check(digest(s) == e["details"]["snapshot_digest"], "snapshot digest mismatch")
                result.append(s)
            return result

    def latest_snapshot_at(self, session_id, cutoff_utc, *, through_sequence=None):
        with self._mutex:
            self._session(session_id)
            sql = ("SELECT * FROM events WHERE session_id=? AND available<=? "
                   "AND kind IN ('snapshot','revision')")
            args = [session_id,stamp(cutoff_utc)]
            if through_sequence is not None:
                sql += " AND sequence<=?"
                args.append(through_sequence)
            row = self._one(sql+" ORDER BY sequence DESC LIMIT 1",args)
            if row is None:
                return None
            e = decode(row)
            s = self._snapshot_ref(session_id,e["snapshot_id"],cutoff_utc)
            check(digest(s)==e["details"]["snapshot_digest"],"snapshot digest mismatch")
            return s

    def candles_at(self, session_id, cutoff_utc, *, timeframe=None, through_sequence=None,
                   revisions=False):
        """Latest visible versions by bar key; optionally retain all visible revisions."""
        with self._mutex:
            self._session(session_id)
            sql = ("SELECT e.* FROM candles c JOIN events e USING(event_id) WHERE c.session_id=? "
                   "AND e.available<=? AND c.receipt<=?")
            args = [session_id,stamp(cutoff_utc),stamp(cutoff_utc)]
            if timeframe is not None:
                check(timeframe in TIMEFRAMES,"unknown timeframe")
                sql += " AND c.timeframe=?"
                args.append(timeframe)
            if through_sequence is not None:
                sql += " AND e.sequence<=?"
                args.append(through_sequence)
            events = [decode(r) for r in self._db.execute(sql+" ORDER BY e.sequence",args)]
            if revisions:
                return events
            latest = {}
            for e in events:
                c = e["details"]["candle"]
                latest[(c["timeframe"],stamp(c["open_utc"]))] = c
            return [latest[k] for k in sorted(latest)]

    def trades_at(self, session_id, cutoff_utc, *, practice, through_sequence=None):
        check(type(practice) is bool, "explicit actual/practice selection required")
        return self.events_at(session_id,cutoff_utc,through_sequence=through_sequence,
                              kinds=("practice_trade" if practice else "manual_fill",))

    def gaps_at(self, session_id, cutoff_utc, *, through_sequence=None):
        with self._mutex:
            self._session(session_id)
            rows = self._db.execute("SELECT * FROM gaps WHERE session_id=? AND detected<=? ORDER BY gap_id",
                                    (session_id,stamp(cutoff_utc))).fetchall()
            # A recovery gap is not visible before detection; at the exact old event
            # sequence it was still unknown, so hide it for that sequence cursor.
            return [dict(r) for r in rows if through_sequence is None or
                    r["after_sequence"] < through_sequence]

    def recovery_state(self, session_id):
        """Recover committed references, not the analysis engine's internal state."""
        with self._mutex:
            self._session(session_id)
            last = self._last_event(session_id)
            s = self._last_snapshot(session_id)
            latest = None if s is None else self._snapshot_ref(session_id,s["snapshot_id"],s["published"]
                        if last is None else last["available"])
            if latest is not None:
                pub = self._one("SELECT * FROM events WHERE snapshot_id=? AND kind IN ('snapshot','revision')",
                                (latest["snapshot_id"],))
                check(decode(pub)["details"]["snapshot_digest"] == digest(latest),"snapshot digest mismatch")
            return dict(last_event_sequence=0 if last is None else last["sequence"],
                        last_snapshot_id=None if latest is None else latest["snapshot_id"],
                        last_snapshot_sequence=None if latest is None else latest["sequence"],
                        gaps=[dict(r) for r in self._db.execute(
                            "SELECT * FROM gaps WHERE session_id=? ORDER BY gap_id",(session_id,))],
                        strategy_state_restored=False)

    def verify(self, session_id):
        """Full ledger scan for explicit audits; normal writes use indexed incremental checks."""
        with self._mutex:
            session = self._session(session_id)
            end = self._last_event(session_id)
            if end is None:
                return {"events":0,"snapshots":0}
            events = self.events_at(session_id,end["available"])
            snapshots = self.snapshots_at(session_id,end["available"])
            # Ledgers recorded before CME session-aligned 4h keep their legacy UTC
            # 4h records; the audit accepts both conventions, writes stay aligned.
            with legacy_utc_4h_records():
                validate_event_sequence(events,json.loads(session["instrument"]))
                validate_snapshot_sequence(snapshots)
            check(len(snapshots)==self._one("SELECT count(*) FROM snapshots WHERE session_id=?",
                                           (session_id,))[0],"unpublished snapshot")
            for row in self._db.execute("SELECT b.* FROM bundle_extras b JOIN snapshots s USING(snapshot_id) "
                                        "WHERE s.session_id=?",(session_id,)):
                decode(row)
            return {"events":len(events),"snapshots":len(snapshots)}

    def bundle_at(self, session_id, cutoff_utc, *, through_sequence=None):
        """Latest originally published dashboard bundle, if the producer supplied one."""
        with self._mutex:
            s = self.latest_snapshot_at(session_id,cutoff_utc,through_sequence=through_sequence)
            if s is None:
                return None
            row = self._one("SELECT * FROM bundle_extras WHERE snapshot_id=?", (s["snapshot_id"],))
            if row is None:
                return {"snapshot":s}
            extras = decode(row)
            ids = extras.pop("candle_event_ids")
            publication = self._one("SELECT * FROM events WHERE snapshot_id=? AND kind IN ('snapshot','revision')",
                                    (s["snapshot_id"],))
            candles = {}
            for tf,refs in ids.items():
                candles[tf] = []
                for ref in refs:
                    e = self._related(session_id,ref,publication["available"])
                    check(e["sequence"] < publication["sequence"] and e["kind"]=="candle",
                          "future or invalid bundle candle")
                    candles[tf].append(e["details"]["candle"])
            return dict(snapshot=s,candles=candles,**extras)

    def export_candles_parquet(self, session_id, cutoff_utc, *, through_sequence=None):
        """Immutable derived Parquet export, never used as replay authority."""
        import pyarrow as pa
        import pyarrow.parquet as pq
        with self._mutex:
            session = self._session(session_id)
            self._allowed(json.loads(session["instrument"]))
            events = self.candles_at(session_id,cutoff_utc,through_sequence=through_sequence,revisions=True)
            rows = [dict(event_id=e["event_id"],sequence=e["sequence"],available_at_utc=e["available_at_utc"],
                         related_event_id=e["related_event_id"],
                         candle_json=canonical_bytes(e["details"]["candle"]).decode(),
                         timeframe=e["details"]["candle"]["timeframe"],
                         bar_open=e["details"]["candle"]["open_utc"],
                         completed=e["details"]["candle"]["completed"],
                         received_at_utc=e["details"]["candle"]["received_at_utc"],
                         open=e["details"]["candle"]["open"],high=e["details"]["candle"]["high"],
                         low=e["details"]["candle"]["low"],close=e["details"]["candle"]["close"],
                         volume=e["details"]["candle"]["volume"]) for e in events]
            schema = pa.schema([(k,pa.string()) for k in ("event_id","available_at_utc","related_event_id",
                                "candle_json","timeframe","bar_open","received_at_utc")]+
                               [("sequence",pa.int64()),("completed",pa.bool_())]+
                               [(k,pa.float64()) for k in ("open","high","low","close")]+
                               [("volume",pa.int64())])
            out = self.directory / ("candles-"+digest([session_id,stamp(cutoff_utc),through_sequence,rows])+".parquet")
            if out.exists():
                return out
            temp = out.with_suffix("."+uuid4().hex+".tmp")
            try:
                pq.write_table(pa.Table.from_pylist(rows,schema=schema),temp,compression="zstd")
                with temp.open("r+b") as f:
                    os.fsync(f.fileno())
                os.replace(temp,out)
            finally:
                temp.unlink(missing_ok=True)
            return out

    def close(self):
        with self._mutex:
            if self._closed:
                return
            try:
                with self._transaction():
                    self._db.execute("DELETE FROM active_sessions")
            finally:
                self._closed = True
                self._db.close()
                self._lock.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
