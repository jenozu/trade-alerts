"""Local export, backup, verification and restore for the journal database."""
from __future__ import annotations

import csv
import hashlib
import io
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .live_contracts import digest
from .session_storage import SessionStorage, decode
from .trading_journal import CATEGORIES, require

DATABASE = "sessions.sqlite3"
CSV_COLUMNS = ("side", "timestamp", "price", "quantity", "contract", "execution_id",
               "commission", "fees", "reason", "account", "trade_id", "category", "setup")


def _cell(value):
    """Spreadsheet programs execute cells that start like a formula."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def export_csv(journal, category):
    require(category in CATEGORIES, "explicit category required")
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for trade in journal.list(category=category):
        for fill in trade["fills"]:
            provenance = fill.get("provenance") or {}
            writer.writerow([_cell(v) for v in (
                fill["side"], fill["executed_at"], fill["price"], fill["quantity"],
                trade["instrument"]["contract_name"],
                provenance.get("external_execution_id") or fill["fill_id"],
                fill["commission"], fill["fees"], fill["reason"], trade["account"],
                trade["trade_id"], category, trade["setup"])])
    return out.getvalue()


def export_journal(journal):
    """Every trade with its full edit history; raw imported rows are omitted."""
    trades = []
    for category in CATEGORIES:
        for trade in journal.list(category=category, include_voided=True):
            trades.append({"trade_id": trade["trade_id"], "category": category,
                           "voided": trade["voided"], "records": journal.audit(trade["trade_id"])})
    return {"format": "trade-alerts-journal-export", "version": 1,
            "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "trades": trades}


def _sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _copy(source, target):
    """SQLite online backup, so a database in WAL mode is copied consistently."""
    src, dst = sqlite3.connect(source), sqlite3.connect(target)
    try:
        src.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")
    finally:
        dst.close()
        src.close()


def backup(storage, folder=None):
    folder = Path(folder) if folder else storage.directory / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = folder / ("journal-%s-%s.sqlite3" % (stamp, uuid4().hex[:6]))
    with storage._mutex:
        copy = sqlite3.connect(target)
        try:
            storage._db.backup(copy)
            copy.execute("PRAGMA journal_mode=DELETE")
        finally:
            copy.close()
    return dict(verify(target), path=str(target), sha256=_sha256(target))


def verify(path):
    """Read-only integrity check of a backup; raises when it cannot be trusted."""
    path = Path(path)
    require(path.is_file(), "backup file not found")
    try:
        db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        try:
            require(db.execute("PRAGMA quick_check").fetchone()[0] == "ok", "database check failed")
            require(not db.execute("PRAGMA foreign_key_check").fetchone(), "broken references")
            require(db.execute("PRAGMA user_version").fetchone()[0] == 1, "unsupported storage version")
            for row in db.execute("SELECT * FROM journal_records"):
                record = decode(row)
                require(record["record_id"] == row["record_id"] and digest(record) == row["digest"],
                        "journal record integrity mismatch")
            return {"trades": db.execute("SELECT count(*) FROM journal_trades").fetchone()[0],
                    "records": db.execute("SELECT count(*) FROM journal_records").fetchone()[0]}
        finally:
            db.close()
    except (sqlite3.Error, RuntimeError) as exc:
        require(False, "not a usable journal backup: " + str(exc))


def restore(backup_path, data_directory):
    """Replace the journal with a verified backup. The app must be closed.

    The current database is backed up first, so a restore can itself be undone.
    """
    counts = verify(backup_path)
    data_directory = Path(data_directory)
    previous = None
    if (data_directory / DATABASE).exists():
        # Opening takes the single-writer lock: fails while the app is running.
        with SessionStorage(data_directory) as storage:
            folder = storage.directory / "backups"
            folder.mkdir(exist_ok=True)
            previous = folder / ("before-restore-%s.sqlite3" % uuid4().hex[:8])
            copy = sqlite3.connect(previous)
            try:
                storage._db.backup(copy)
                copy.execute("PRAGMA journal_mode=DELETE")
            finally:
                copy.close()
    data_directory.mkdir(parents=True, exist_ok=True)
    staged = data_directory / (DATABASE + ".restoring")
    staged.unlink(missing_ok=True)
    _copy(backup_path, staged)
    for suffix in ("-wal", "-shm"):
        (data_directory / (DATABASE + suffix)).unlink(missing_ok=True)
    os.replace(staged, data_directory / DATABASE)
    with SessionStorage(data_directory):
        pass  # reopen runs the storage integrity checks
    return dict(counts, previous=None if previous is None else str(previous))
