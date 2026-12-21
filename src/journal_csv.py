"""Generic user-mapped CSV import. No assumed provider CSV schema."""
from __future__ import annotations

import csv
import hashlib
import io
from datetime import datetime, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from .live_contracts import digest
from .trading_journal import require, identifier, fill_data, calculate_metrics
from .session_storage import now

REQUIRED = {"side","timestamp","price","quantity","contract"}
OPTIONAL = {"execution_id","commission","fees","reason"}


def normalize_timestamp(value, zone=None, timestamp_format=None):
    dt = datetime.strptime(value,timestamp_format) if timestamp_format else datetime.fromisoformat(value)
    if dt.tzinfo is None:
        require(zone is not None,"naive timestamp requires explicit timezone")
        z = ZoneInfo(zone)
        candidates = {dt.replace(tzinfo=z,fold=f).astimezone(timezone.utc) for f in (0,1)}
        valid = [d for d in candidates if d.astimezone(z).replace(tzinfo=None) == dt]
        require(len(valid) == 1,"ambiguous or nonexistent local timestamp; supply UTC offset")
        dt = valid[0]
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _prepare(journal, trade_id, content, *, mapping, source, scope, zone=None,
             timestamp_format=None, side_mapping=None, delimiter=","):
    require(isinstance(content,bytes),"CSV input must be bytes")
    identifier(source)
    identifier(scope)
    require(set(mapping) >= REQUIRED and set(mapping) <= REQUIRED|OPTIONAL and
            len(set(mapping.values())) == len(mapping),"invalid or ambiguous CSV mapping")
    require(all(isinstance(v,str) and v for v in mapping.values()),"invalid CSV column")
    require(isinstance(delimiter,str) and len(delimiter)==1,"single-character delimiter required")
    sides = side_mapping if side_mapping is not None else {"buy":"buy","sell":"sell","Buy":"buy","Sell":"sell"}
    sha = hashlib.sha256(content).hexdigest()
    trade = journal.get(trade_id)
    require(trade["category"] != "hypothetical","cannot import into hypothetical setup")
    require(trade["voided"] is None,"trade is voided; no further changes")
    result = dict(file_sha256=sha,trade_id=trade_id,source=source,scope=scope,rows=[],errors=[])
    rows = result["rows"]
    try:
        reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"),newline=""),
                                delimiter=delimiter,strict=True)
        headers = reader.fieldnames or []
        require(len(set(headers)) == len(headers) and set(mapping.values()) <= set(headers),
                "missing or duplicate CSV headers")
        for row in reader:
            line = reader.line_num
            try:
                require(None not in row and all(v is not None for v in row.values()),"malformed CSV row")
                def val(k):
                    v = row[mapping[k]].strip() if k in mapping else ""
                    return v or None
                require(val("contract") in (trade["instrument"]["contract_name"],
                                             trade["instrument"]["contract_id"]),
                        "CSV row exact contract mismatch")
                external = val("execution_id")
                if "execution_id" in mapping:
                    require(external is not None,"mapped execution ID missing")
                origin = dict(source=source,scope=scope,file_sha256=sha,row=line,
                              # Only mapped columns are retained; extra export columns are dropped.
                              raw={c: row[c] for c in mapping.values()},
                              field_mapping=dict(mapping),timezone=zone,timestamp_format=timestamp_format,
                              external_execution_id=external)
                key = journal.resolve_source_key(trade["category"],
                    digest([source,scope,"external",external] if external is not None
                           else [source,scope,"file",sha,line]))
                f = fill_data(fill_id="fill:"+uuid4().hex,side=sides[val("side")],
                              executed_at=normalize_timestamp(val("timestamp"),zone,timestamp_format),
                              price=val("price"),quantity=int(val("quantity")),
                              commission=val("commission"),fees=val("fees"),reason=val("reason"),
                              provenance=origin)
                require(f["executed_at"] <= now(),"future execution")
                rows.append(dict(row=line,source_key=key,fill=f,status="new"))
            except (ValueError,TypeError,KeyError,ArithmeticError) as exc:
                result["errors"].append(dict(row=line,error=str(exc)))
    except (UnicodeError,csv.Error,ValueError) as exc:
        result["errors"].append(dict(row=None,error=str(exc)))
    if not rows and not result["errors"]:
        result["errors"].append(dict(row=None,error="CSV contains no executions"))
    # No-ID identical economics in different files are ambiguous, not automatically discarded.
    # Within the exact same file the row position distinguishes genuine partial fills.
    signature_fields = ("side","executed_at","price","quantity")
    compare_fields = signature_fields+("commission","fees")
    prior = {}
    all_originals = []
    for other in journal.list(category=trade["category"]):
        voided = {f["fill_id"] for f in other["voided_fills"]}
        for rec in journal.history(other["trade_id"]):
            if rec["kind"] == "fill":
                original = rec["data"]
                if original["fill_id"] not in voided:
                    all_originals.append((other,original))
                keyrow = journal.storage._one("SELECT source_key FROM journal_execution_keys WHERE fill_id=?",
                                               (original["fill_id"],))
                prior[keyrow[0]] = (other["trade_id"],original)
    for r in rows:
        f,key = r["fill"],r["source_key"]
        try:
            if key in prior:
                tid,old = prior[key]
                require(tid == trade_id and all(old[k]==f[k] for k in compare_fields),
                        "execution identity conflicts with an existing fill")
                r["status"] = "duplicate"
                f["fill_id"] = old["fill_id"]
                continue
            for other,old in all_originals:
                if other["instrument"]["contract_name"] != trade["instrument"]["contract_name"]:
                    continue
                if other["account"] and trade["account"] and other["account"] != trade["account"]:
                    continue  # the same fill price in two named accounts is not a duplicate
                prov = old.get("provenance") or {}
                if prov.get("file_sha256") == sha and prov.get("source")==source and prov.get("scope")==scope:
                    continue
                if (f["provenance"]["external_execution_id"] is not None and
                        prov.get("external_execution_id") is not None and
                        prov.get("source")==source and prov.get("scope")==scope):
                    continue  # distinct authoritative IDs may have identical economics
                require(not all(old[k]==f[k] for k in signature_fields),
                        "possible duplicate across files/manual entry; reconcile explicitly")
            prior[key] = (trade_id,f)
            trade["fills"].append(f)
            calculate_metrics(trade)
        except ValueError as exc:
            r["status"] = "invalid"
            result["errors"].append(dict(row=r["row"],error=str(exc)))
    return result


def preview_csv(journal, trade_id, content, **options):
    """No writes; caller may review mapping/errors/duplicates and exact row order."""
    with journal.storage._mutex:
        return _prepare(journal,trade_id,content,**options)


def import_csv(journal, trade_id, content, **options):
    """Revalidate inside the write transaction; all new rows commit or none."""
    with journal.storage._transaction():
        p = _prepare(journal,trade_id,content,**options)
        if p["errors"]:
            return p
        for r in p["rows"]:
            if r["status"] == "new":
                journal._add_fill(trade_id,r["fill"],r["source_key"])
                r["status"] = "imported"
        return p
