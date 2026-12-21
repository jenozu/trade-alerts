"""Whole-file CSV import: executions are grouped into flat-to-flat trades.

A preview is the real import run inside a transaction that is always rolled back,
so what the user reviews is exactly what a commit would do. All rows or none.
"""
from __future__ import annotations

import csv
import hashlib
import io
from uuid import uuid4

from .journal_csv import normalize_timestamp
from .live_contracts import digest
from .session_storage import now
from .trading_journal import account_label, fill_data, identifier, manual_instrument, require

REQUIRED = ("side", "timestamp", "price", "quantity", "contract")
OPTIONAL = ("execution_id", "commission", "fees", "reason", "account")
MAX_ROWS = 2000
SIDES = {"buy": "buy", "b": "buy", "bot": "buy", "sell": "sell", "s": "sell", "sld": "sell"}


class _Discard(Exception):
    pass


def default_mapping(headers):
    """Only exact (case-insensitive) header names are mapped; nothing is guessed."""
    lower = {h.strip().lower(): h for h in headers}
    return {key: lower[key] for key in REQUIRED + OPTIONAL if key in lower}


def _rows(content, mapping, delimiter):
    require(isinstance(content, bytes), "CSV input must be bytes")
    require(isinstance(delimiter, str) and len(delimiter) == 1, "single-character delimiter required")
    try:
        reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""),
                                delimiter=delimiter, strict=True)
        headers = reader.fieldnames or []
        require(len(set(headers)) == len(headers), "duplicate CSV headers")
        mapping = dict(mapping) if mapping else default_mapping(headers)
        require(set(REQUIRED) <= set(mapping), "CSV needs columns: " + ", ".join(REQUIRED))
        require(set(mapping) <= set(REQUIRED + OPTIONAL) and len(set(mapping.values())) == len(mapping)
                and set(mapping.values()) <= set(headers), "invalid or ambiguous CSV mapping")
        out = []
        for row in reader:
            require(len(out) < MAX_ROWS, "CSV has more than %d executions" % MAX_ROWS)
            out.append((reader.line_num, row))
    except (UnicodeError, csv.Error) as exc:
        require(False, "unreadable CSV: " + str(exc))
    require(bool(out), "CSV contains no executions")
    return mapping, out


def ingest_csv(journal, content, *, category, source, commit=False, account=None, zone=None,
               timestamp_format=None, mapping=None, delimiter=",", setup=None,
               verified=False, synthetic=False):
    """Return counts and row errors only; raw file content never leaves this function."""
    require(category in ("actual", "practice"),
            "files import into actual or practice; replay comes from the replay engine")
    identifier(source)
    default_account = account_label(account)
    require(category != "actual" or not synthetic, "actual trades cannot be synthetic")
    mapping, raw_rows = _rows(content, mapping, delimiter)
    sha = hashlib.sha256(content).hexdigest()
    report = {"rows": len(raw_rows), "imported": 0, "duplicate": 0, "trades_created": 0,
              "trades_extended": 0, "open_trades": 0, "errors": [], "committed": False}
    parsed = []
    for line, row in raw_rows:
        try:
            require(None not in row and all(v is not None for v in row.values()), "malformed CSV row")

            def val(key):
                v = row[mapping[key]].strip() if key in mapping else ""
                return v or None
            require(val("contract") is not None and val("side") is not None
                    and val("timestamp") is not None and val("price") is not None
                    and val("quantity") is not None, "required value is blank")
            side = SIDES.get(val("side").lower())
            require(side is not None, "side must be buy or sell")
            external = val("execution_id")
            require("execution_id" not in mapping or external is not None, "execution ID is blank")
            instrument = manual_instrument(val("contract"), verified=verified, synthetic=synthetic)
            owner = account_label(val("account")) or default_account
            scope = owner or "default"
            key = digest([source, scope, "external", external] if external is not None
                         else [source, scope, "file", sha, line])
            fill = fill_data(
                fill_id="fill:" + uuid4().hex, side=side,
                executed_at=normalize_timestamp(val("timestamp"), zone, timestamp_format),
                price=val("price"), quantity=int(val("quantity")), commission=val("commission"),
                fees=val("fees"), reason=val("reason"),
                provenance=dict(source=source, scope=scope, file_sha256=sha, row=line,
                                raw={c: row[c] for c in mapping.values()},
                                field_mapping=dict(mapping), timezone=zone,
                                timestamp_format=timestamp_format,
                                external_execution_id=external))
            require(fill["executed_at"] <= now(), "future execution")
            parsed.append((fill["executed_at"], line, owner, instrument, key, fill))
        except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
            report["errors"].append({"row": line, "error": str(exc)})
    if report["errors"]:
        return report
    parsed.sort(key=lambda p: (p[0], p[1]))
    try:
        with journal.storage._transaction():
            _apply(journal, parsed, category, setup, sha, report)
            if report["errors"] or not commit:
                raise _Discard
    except _Discard:
        pass
    report["committed"] = commit and not report["errors"]
    return report


def _apply(journal, parsed, category, setup, sha, report):
    existing = journal.list(category=category)
    known, economics, open_trades = {}, [], {}
    for trade in journal.list(category=category, include_voided=True):
        voided = {f["fill_id"] for f in trade["voided_fills"]}
        for record in journal.history(trade["trade_id"]):
            if record["kind"] != "fill" or trade["voided"] is not None:
                continue
            fill = record["data"]
            row = journal.storage._one("SELECT source_key FROM journal_execution_keys WHERE fill_id=?",
                                       (fill["fill_id"],))
            known[row[0]] = fill
            if fill["fill_id"] not in voided:
                economics.append((trade["account"], trade["instrument"]["contract_name"], fill))
    for trade in existing:
        if trade["metrics"]["status"] == "open":
            key = (trade["account"], trade["instrument"]["contract_name"])
            open_trades.setdefault(key, []).append(trade["trade_id"])
    created, extended = set(), set()
    fields = ("side", "executed_at", "price", "quantity")
    for _, line, owner, instrument, key, fill in parsed:
        try:
            key = journal.resolve_source_key(category, key)
            if key in known:
                old = known[key]
                require(all(old[k] == fill[k] for k in fields + ("commission", "fees")),
                        "execution identity conflicts with an existing fill")
                report["duplicate"] += 1
                continue
            provenance = fill["provenance"]
            for other_owner, contract, old in economics:
                prov = old.get("provenance") or {}
                if contract != instrument["contract_name"] or prov.get("file_sha256") == sha:
                    continue
                if other_owner and owner and other_owner != owner:
                    continue
                if (provenance["external_execution_id"] and prov.get("external_execution_id")
                        and prov.get("source") == provenance["source"]):
                    continue
                require(not all(old[k] == fill[k] for k in fields),
                        "possible duplicate of an execution already in the journal")
            group = (owner, instrument["contract_name"])
            candidates = open_trades.get(group, [])
            require(len(candidates) < 2,
                    "more than one open trade for this contract and account; close or void one first")
            if candidates:
                trade_id = candidates[0]
                trade = journal.get(trade_id)
                entry = "buy" if trade["direction"] == "long" else "sell"
                require(fill["side"] == entry or fill["quantity"] <= trade["metrics"]["open_quantity"],
                        "one execution reverses the position; split it into an exit row and an entry row")
                if trade_id not in created:
                    extended.add(trade_id)
            else:
                trade_id = journal._create(
                    category=category, instrument=instrument, account=owner, setup=setup,
                    direction="long" if fill["side"] == "buy" else "short")
                created.add(trade_id)
                open_trades[group] = [trade_id]
            journal._add_fill(trade_id, fill, key)
            if journal.get(trade_id)["metrics"]["status"] == "closed":
                open_trades[group] = []
            known[key] = fill
            economics.append((owner, instrument["contract_name"], fill))
            report["imported"] += 1
        except ValueError as exc:
            report["errors"].append({"row": line, "error": str(exc)})
            return
    report["trades_created"], report["trades_extended"] = len(created), len(extended)
    report["open_trades"] = sum(len(v) for v in open_trades.values())
