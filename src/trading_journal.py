"""Local append-only execution journal on the SessionStorage writer/SQLite DB.

No provider calls. Journal records are separate from market recording events so
closed sessions and disabled provider retention do not prevent personal imports.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import PurePath, PureWindowsPath
from uuid import uuid4
import re
import sqlite3

from .live_contracts import canonical_bytes, digest, validate_instrument
from .session_storage import SessionStorage, decode, now, stamp

CATEGORIES = ("actual", "practice", "replay", "hypothetical")
# Index points are identical for both contracts; dollar value per point is not.
CONTRACT_SPECS = {
    "MNQ": {"tick_size": 0.25, "tick_value": 0.5, "point_multiplier": 2},
    "NQ": {"tick_size": 0.25, "tick_value": 5, "point_multiplier": 20},
}
ACCOUNT_LIMIT = 40
CONTEXT_FIELDS = ("session", "market_context", "execution_notes")
STRATEGY_FIELDS = ("provider", "version", "reference_id", "captured_at", "summary")
TEXT_LIMIT = 4000
OBSERVATIONS = (
    "entered_too_early", "entered_without_confirmation", "entered_late",
    "oversized_position", "moved_stop_without_justification", "exited_prematurely",
    "revenge_trading", "fear_of_missing_out", "distraction_during_execution",
    "followed_plan", "valid_setup_loss",
)


class JournalError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise JournalError(message)


def identifier(value):
    require(isinstance(value, str) and bool(value.strip()), "nonempty ID required")
    return value


def decimal(value, *, tick=False, positive=False):
    require(not isinstance(value, bool), "boolean is not numeric")
    try:
        n = Decimal(str(value))
        require(n.is_finite() and n >= 0 and (not positive or n > 0),
                "finite nonnegative value required")
        require(not tick or n % Decimal(".25") == 0, "price off 0.25 tick grid")
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise JournalError("invalid numeric value") from exc
    require(len(n.as_tuple().digits) <= 24 and -12 <= n.adjusted() <= 12,
            "numeric value outside supported precision/range") if n else None
    s = format(n, "f") if n else "0"
    return s.rstrip("0").rstrip(".") if "." in s else s


def quantity(n):
    require(type(n) is int and n > 0, "positive integer contract quantity required")
    return n


def optional_price(n):
    return None if n is None else decimal(n, tick=True, positive=True)


def time_utc(value):
    try:
        return stamp(value)
    except (ValueError, TypeError, AttributeError) as exc:
        raise JournalError("explicit UTC timestamp required") from exc


def instrument_metadata(value, category):
    """MNQ uses the shared live contract; NQ is journal-only with the same rules."""
    if isinstance(value, dict) and value.get("symbol") == "NQ":
        spec = CONTRACT_SPECS["NQ"]
        require(str(value.get("contract_name", "")).startswith("NQ"), "NQ contract name required")
        for key, expected in spec.items():
            require(decimal(value.get(key)) == decimal(expected), "NQ metadata mismatch")
        synthetic = value.get("data_source") == "synthetic"
        contract_id = str(value.get("contract_id", ""))
        require(contract_id.startswith("SYNTH:NQ:") if synthetic
                else not contract_id.startswith("SYNTH:"), "NQ contract identity mismatch")
        proxy = dict(value, symbol="MNQ", contract_name="M" + value["contract_name"],
                     tick_value=0.5, point_multiplier=2,
                     contract_id=contract_id.replace(":NQ:", ":MNQ:").replace(".NQ.", ".MNQ."))
        validate_instrument(proxy)
        i = dict(value)
    else:
        i = validate_instrument(value)
    require(re.fullmatch(i["symbol"] + r"[HMUZ]\d{1,4}", i["contract_name"]) is not None,
            "exact dated MNQ or NQ contract name required")
    require(i["data_source"] == "synthetic" or i["metadata_verified"],
            "verified instrument metadata required")
    require(category != "actual" or i["data_source"] not in ("synthetic", "reconstructed"),
            "actual trades require verified non-synthetic instrument")
    return i


def manual_instrument(contract_name, *, verified=False, synthetic=False):
    """Identity for a user-entered trade. Never a provider or brokerage verification."""
    require(isinstance(contract_name, str), "contract name required")
    name = contract_name.strip().upper()
    match = re.fullmatch(r"(MNQ|NQ)[HMUZ]\d{1,4}", name)
    require(match is not None, "contract must be a dated MNQ or NQ name such as MNQZ26")
    require(synthetic or verified is True,
            "confirm you checked the contract month and size before recording")
    symbol = match.group(1)
    return dict(symbol=symbol, contract_name=name,
                contract_id=("SYNTH:%s:%s" if synthetic else "MANUAL:%s:%s") % (symbol, name),
                rollover_id="manual-entry", currency="USD",
                data_source="synthetic" if synthetic else "recorded",
                metadata_verified=not synthetic, **CONTRACT_SPECS[symbol])


def _text(value, label, limit=TEXT_LIMIT):
    require(value is None or isinstance(value, str), label + " must be text")
    value = None if value is None else value.strip()
    require(value is None or len(value) <= limit, label + " is too long")
    return value or None


def account_label(value):
    value = _text(value, "account label", ACCOUNT_LIMIT)
    require(value is None or re.search(r"\d{6,}", value) is None,
            "use an account nickname, not an account number")
    return value


def context_data(value):
    if value is None:
        return {}
    require(isinstance(value, dict) and set(value) <= set(CONTEXT_FIELDS), "unknown context field")
    return {k: v for k, v in ((k, _text(value[k], k)) for k in value) if v is not None}


def strategy_data(value):
    """Reserved hand-off shape for a future strategy module. Stored, never trusted."""
    if value is None:
        return None
    require(isinstance(value, dict) and set(value) <= set(STRATEGY_FIELDS),
            "unknown strategy context field")
    for key in ("provider", "version", "reference_id"):
        require(_text(value.get(key), key, 200) is not None, "strategy context needs " + key)
    out = {k: _text(v, k) for k, v in value.items()}
    if out.get("captured_at") is not None:
        out["captured_at"] = time_utc(out["captured_at"])
    return dict(out, validated=False)


def plan_data(direction, planned_at=None, entry=None, stop=None, size=None, targets=()):
    p = dict(planned_at=None if planned_at is None else time_utc(planned_at),
             entry=optional_price(entry), stop=optional_price(stop),
             quantity=None if size is None else quantity(size),
             targets=[decimal(t, tick=True, positive=True) for t in targets])
    if p["entry"] is not None and p["stop"] is not None:
        require((Decimal(p["entry"]) > Decimal(p["stop"])) == (direction == "long")
                and p["entry"] != p["stop"], "initial stop must be on risk side")
    return p


def fill_data(*, fill_id, side, executed_at, price, quantity: int,
              commission=None, fees=None, reason=None, provenance=None):
    require(side in ("buy", "sell"), "buy or sell required")
    require(reason is None or isinstance(reason, str), "reason must be text")
    return dict(fill_id=identifier(fill_id), side=side, executed_at=time_utc(executed_at),
                price=decimal(price, tick=True, positive=True),
                quantity=globals()["quantity"](quantity),
                commission=None if commission is None else decimal(commission),
                fees=None if fees is None else decimal(fees),
                reason=reason, provenance=provenance)


def _fee(fill):
    if fill["commission"] is None or fill["fees"] is None:
        return None
    return Decimal(fill["commission"]) + Decimal(fill["fees"])


def calculate_metrics(trade):
    """FIFO lot matching, USD, positive quantities, no mark-to-market.

    Decimal strings on output; points are quantity-weighted on closed lots.
    Initial planned risk uses the original explicit plan, not later stop edits.
    Net realized uses pro-rata entry commissions/fees and actual exit costs.
    """
    with localcontext() as ctx:
        ctx.prec = 34
        i = instrument_metadata(trade["instrument"], trade["category"])
        multiplier = Decimal(str(i["point_multiplier"]))
        entry_side = "buy" if trade["direction"] == "long" else "sell"
        sign = Decimal(1 if entry_side == "buy" else -1)
        lots, position, peak, entered, exited = [], 0, 0, 0, 0
        entry_value = exit_value = matched_value = pnl_points = allocated = Decimal(0)
        fees_known = True
        first = last = None
        first_price = None
        first_quantity = None
        opening_cost_basis = Decimal(0)
        opening_quantity = 0
        opening_stop_valid = True
        original_stop = trade["plan"]["stop"]
        # The caller supplies exchange/CSV row ordering for same timestamps.
        # Do not reorder by price, side or inferred intrabar movement.
        for f in trade["fills"]:
            q, px, at = f["quantity"], Decimal(f["price"]), f["executed_at"]
            require(last is None or at >= last, "execution timestamps out of order")
            require(not (entered and position == 0), "trade already flat; create a new trade")
            last = at
            cost = _fee(f)
            if f["side"] == entry_side:
                if first is None:
                    first, first_price, first_quantity = at, px, q
                if not exited:
                    opening_cost_basis += px*q
                    opening_quantity += q
                    if original_stop is not None and sign*(px-Decimal(original_stop)) <= 0:
                        opening_stop_valid = False
                lots.append([q, px, cost, q])
                entered += q
                position += q
                peak = max(peak, position)
                entry_value += px*q
            else:
                require(position >= q, "exit exceeds open position or precedes entry")
                exited += q
                exit_value += px*q
                position -= q
                if cost is None:
                    fees_known = False
                else:
                    allocated += cost
                remaining = q
                while remaining:
                    lot = lots[0]
                    take = min(lot[0], remaining)
                    matched_value += lot[1]*take
                    pnl_points += sign*(px-lot[1])*take
                    if lot[2] is None:
                        fees_known = False
                    else:
                        allocated += lot[2]*take/lot[3]
                    lot[0] -= take
                    remaining -= take
                    if not lot[0]:
                        lots.pop(0)
        gross = pnl_points*multiplier if exited else None
        net = gross-allocated if gross is not None and fees_known else None
        p = trade["plan"]
        initial_risk = actual_first_risk = actual_opening_risk = None
        # Retrospective user-declared plan time is not proof of contemporaneous recording.
        timely = p["planned_at"] is not None and (first is None or p["planned_at"] <= first)
        if timely and p["stop"] is not None:
            stop = Decimal(p["stop"])
            if p["entry"] is not None and p["quantity"] is not None:
                risk = sign*(Decimal(p["entry"])-stop)
                if risk > 0:
                    initial_risk = risk*p["quantity"]*multiplier
            if first_price is not None and sign*(first_price-stop) > 0:
                actual_first_risk = sign*(first_price-stop)*first_quantity*multiplier
            if opening_quantity and opening_stop_valid:
                actual_opening_risk = sign*(opening_cost_basis-stop*opening_quantity)*multiplier
        def out(n):
            return None if n is None else format(n, "f")
        def divide(n, d):
            return None if not d or n is None else out(n/d)
        total_costs = [_fee(f) for f in trade["fills"]]
        total_fees = (sum(total_costs, Decimal(0)) if total_costs
                      and all(v is not None for v in total_costs) else None)
        closed = bool(entered and not position)
        return dict(currency="USD", status="closed" if closed else "open" if entered else "unexecuted",
                    entry_at=first, exit_at=last if closed else None,
                    entry_quantity=entered, exit_quantity=exited, open_quantity=position,
                    peak_position_quantity=peak, weighted_entry_price=divide(entry_value,entered),
                    weighted_exit_price=divide(exit_value,exited),
                    matched_entry_price=divide(matched_value,exited),
                    realized_points=divide(pnl_points,exited),
                    realized_contract_points=out(pnl_points) if exited else None,
                    gross_realized_usd=out(gross), net_realized_usd=out(net),
                    realized_costs_usd=out(allocated) if exited and fees_known else None,
                    total_execution_costs_usd=out(total_fees),
                    initial_planned_risk_usd=out(initial_risk),
                    actual_first_fill_risk_at_original_stop_usd=out(actual_first_risk),
                    actual_opening_risk_at_original_stop_usd=out(actual_opening_risk),
                    realized_gross_r=divide(gross,initial_risk),
                    realized_net_r=divide(net,initial_risk),
                    holding_seconds=(datetime.fromisoformat(last)-datetime.fromisoformat(first)).total_seconds()
                    if closed else None)


_TRADES_TABLE = ("CREATE TABLE {name}(trade_id TEXT PRIMARY KEY, category TEXT NOT NULL "
                 "CHECK(category IN ('actual','hypothetical','practice','replay')))")


def _immutable(db, table):
    for op in ("UPDATE", "DELETE"):
        db.execute(f"CREATE TRIGGER immutable_{table}_{op.lower()} BEFORE {op} ON {table} "
                   "BEGIN SELECT RAISE(ABORT,'immutable journal'); END")


class TradingJournal:
    """Use the SAME open SessionStorage instance; no second connection/writer."""

    def __init__(self, storage: SessionStorage):
        self.storage = storage
        with storage._transaction():
            db = storage._db
            db.execute("CREATE TABLE IF NOT EXISTS journal_schema(version INTEGER PRIMARY KEY CHECK(version=1))")
            row = db.execute("SELECT version FROM journal_schema").fetchall()
            if not row:
                require(not db.execute("SELECT name FROM sqlite_master WHERE name IN "
                                       "('journal_trades','journal_records','journal_execution_keys')").fetchone(),
                        "unversioned journal tables")
                db.execute("INSERT INTO journal_schema VALUES(1)")
                db.execute(_TRADES_TABLE.format(name="journal_trades"))
                db.execute("CREATE TABLE journal_records(sequence INTEGER PRIMARY KEY AUTOINCREMENT, "
                           "record_id TEXT UNIQUE NOT NULL, trade_id TEXT NOT NULL REFERENCES journal_trades, "
                           "kind TEXT NOT NULL, recorded_at TEXT NOT NULL, payload BLOB NOT NULL,digest TEXT NOT NULL)")
                db.execute("CREATE INDEX journal_history ON journal_records(trade_id,sequence)")
                db.execute("CREATE TABLE journal_execution_keys(category TEXT NOT NULL, source_key TEXT NOT NULL, "
                           "trade_id TEXT NOT NULL REFERENCES journal_trades,fill_id TEXT UNIQUE NOT NULL, "
                           "PRIMARY KEY(category,source_key))")
                for table in ("journal_schema","journal_trades","journal_records","journal_execution_keys"):
                    _immutable(db, table)
            else:
                require(len(row) == 1 and row[0][0] == 1, "unsupported journal schema")
                for table in ("journal_trades","journal_records","journal_execution_keys"):
                    require(db.execute("SELECT name FROM sqlite_master WHERE name=?",(table,)).fetchone(),
                            "journal schema incomplete")
        self._allow_practice_category()

    def _allow_practice_category(self):
        """One-time widening of the category constraint, after a local backup."""
        storage = self.storage
        with storage._mutex:
            db = storage._db
            sql = db.execute("SELECT sql FROM sqlite_master WHERE name='journal_trades'").fetchone()[0]
            if "'practice'" in sql:
                return
            folder = storage.directory / "backups"
            folder.mkdir(exist_ok=True)
            target = sqlite3.connect(folder / ("before-practice-category-%s.sqlite3" % uuid4().hex[:8]))
            try:
                db.backup(target)
            finally:
                target.close()
            db.execute("PRAGMA foreign_keys=OFF")
            try:
                with storage._transaction():
                    db.execute(_TRADES_TABLE.format(name="journal_trades_next"))
                    db.execute("INSERT INTO journal_trades_next SELECT trade_id,category FROM journal_trades")
                    db.execute("DROP TABLE journal_trades")
                    db.execute("ALTER TABLE journal_trades_next RENAME TO journal_trades")
                    _immutable(db, "journal_trades")
                    require(not db.execute("PRAGMA foreign_key_check").fetchone(),
                            "journal migration broke references")
            finally:
                db.execute("PRAGMA foreign_keys=ON")

    def _append(self, trade_id, kind, payload, record_id=None):
        rid = record_id or "journal:"+uuid4().hex
        record = dict(record_id=rid, trade_id=trade_id, kind=kind, recorded_at=now(), data=payload)
        self.storage._db.execute("INSERT INTO journal_records(record_id,trade_id,kind,recorded_at,payload,digest) "
                                 "VALUES(?,?,?,?,?,?)",
                                 (rid,trade_id,kind,record["recorded_at"],canonical_bytes(record),digest(record)))
        return rid

    def create(self, **fields):
        with self.storage._transaction():
            return self._create(**fields)

    def _create(self, *, category, instrument, direction, trade_id=None, setup=None,
                planned_at=None, planned_entry=None, planned_stop=None, planned_quantity=None,
                planned_targets=(), reasoning=None, account=None, context=None,
                strategy_context=None):
        """Caller already holds the storage transaction."""
        require(category in CATEGORIES, "explicit trade category required")
        require(direction in ("long","short"), "long or short required")
        i = instrument_metadata(instrument,category)
        tid = identifier(trade_id or "trade:"+uuid4().hex)
        p = plan_data(direction,planned_at,planned_entry,planned_stop,planned_quantity,planned_targets)
        require(p["planned_at"] is None or p["planned_at"] <= now(), "future plan time")
        require(setup is None or isinstance(setup,str), "setup must be text")
        require(reasoning is None or isinstance(reasoning,str), "reasoning must be text")
        data = dict(category=category,instrument=i,direction=direction,
                    plan=p,setup=setup,reasoning=reasoning)
        # Only write the newer optional keys when used, so older records stay identical.
        if account_label(account) is not None:
            data["account"] = account_label(account)
        if context_data(context):
            data["context"] = context_data(context)
        if strategy_context is not None:
            data["strategy_context"] = strategy_data(strategy_context)
        require(not self.storage._one("SELECT 1 FROM journal_trades WHERE trade_id=?",(tid,)),
                "duplicate trade ID")
        self.storage._db.execute("INSERT INTO journal_trades VALUES(?,?)",(tid,category))
        self._append(tid,"create",data)
        return tid

    def history(self, trade_id, *, cutoff_utc=None):
        with self.storage._mutex:
            require(not self.storage._closed, "storage closed")
            sql = "SELECT * FROM journal_records WHERE trade_id=?"
            args = [trade_id]
            if cutoff_utc is not None:
                sql += " AND recorded_at<=?"
                args.append(time_utc(cutoff_utc))
            rows = self.storage._db.execute(sql+" ORDER BY sequence",args).fetchall()
            result = []
            for r in rows:
                rec = decode(r)
                require(all(rec[k] == r[k] for k in ("record_id","trade_id","kind","recorded_at")),
                        "journal index integrity mismatch")
                result.append(rec)
            require(bool(result), "unknown or not-yet-visible journal trade")
            return result

    def get(self, trade_id, *, cutoff_utc=None):
        records = self.history(trade_id,cutoff_utc=cutoff_utc)
        trade = dict(trade_id=trade_id, **records[0]["data"], fills=[], notes=[],
                     stops=[], decisions={}, corrections=[], amendments=[],
                     voided_fills=[], voided=None, review=None)
        trade.setdefault("account", None)
        trade.setdefault("context", {})
        trade.setdefault("strategy_context", None)
        for rec in records[1:]:
            d, kind = rec["data"], rec["kind"]
            if kind == "fill":
                trade["fills"].append(d)
                trade["decisions"][d["fill_id"]] = {"status":"unavailable"}
            elif kind == "correction":
                n = next(j for j,f in enumerate(trade["fills"]) if f["fill_id"] == d["fill_id"])
                trade["fills"][n] = d["replacement"]
                trade["corrections"].append(d)
                # A corrected execution time can invalidate prior decision context.
                trade["decisions"][d["fill_id"]] = {"status":"unavailable"}
            elif kind == "note":
                trade["notes"].append(d)
            elif kind == "amend":
                for key, value in d["changes"].items():
                    trade[key] = value
                trade["amendments"].append(dict(d, recorded_at=rec["recorded_at"]))
            elif kind == "review":
                trade["review"] = d
            elif kind == "void_fill":
                trade["voided_fills"].append(next(f for f in trade["fills"]
                                                  if f["fill_id"] == d["fill_id"]))
                trade["fills"] = [f for f in trade["fills"] if f["fill_id"] != d["fill_id"]]
                trade["decisions"].pop(d["fill_id"], None)
            elif kind == "void":
                trade["voided"] = d["reason"]
            elif kind == "stop":
                trade["stops"].append(dict(record_id=rec["record_id"],**d))
                trade["decisions"][rec["record_id"]] = {"status":"unavailable"}
            elif kind == "decision":
                trade["decisions"][d["decision_id"]] = d
        trade["decisions"].setdefault("plan",{"status":"unavailable"})
        trade["metrics"] = calculate_metrics(trade)
        return trade

    def list(self, *, category, cutoff_utc=None, include_voided=False):
        require(category in CATEGORIES, "explicit category required")
        with self.storage._mutex:
            sql = ("SELECT t.trade_id FROM journal_trades t JOIN journal_records r USING(trade_id) "
                   "WHERE t.category=? AND r.kind='create'")
            args = [category]
            if cutoff_utc is not None:
                sql += " AND r.recorded_at<=?"
                args.append(time_utc(cutoff_utc))
            trades = [self.get(r[0],cutoff_utc=cutoff_utc) for r in
                      self.storage._db.execute(sql+" ORDER BY r.sequence",args).fetchall()]
            return trades if include_voided else [t for t in trades if t["voided"] is None]

    def resolve_source_key(self, category, source_key):
        """A voided trade releases its executions so a corrected import can reuse them."""
        while True:
            key = self.storage._one("SELECT trade_id FROM journal_execution_keys "
                                    "WHERE category=? AND source_key=?",(category,source_key))
            if not key or self.get(key["trade_id"])["voided"] is None:
                return source_key
            source_key = digest([source_key,"after-void",key["trade_id"]])

    def _open_trade(self, trade_id):
        trade = self.get(trade_id)
        require(trade["voided"] is None, "trade is voided; no further changes")
        return trade

    def _require_stops_inside(self, trade, metrics=None):
        metrics = metrics or calculate_metrics(trade)
        for stop in trade["stops"]:
            require(metrics["entry_at"] is not None and stop["changed_at"] >= metrics["entry_at"]
                    and (metrics["exit_at"] is None or stop["changed_at"] <= metrics["exit_at"]),
                    "change would invalidate stop history")

    def _add_fill(self, trade_id, fill, source_key):
        trade = self._open_trade(trade_id)
        source_key = self.resolve_source_key(trade["category"], source_key)
        require(trade["category"] != "hypothetical", "hypothetical setup cannot contain executions")
        require(fill["executed_at"] <= now(), "future execution")
        key = self.storage._one("SELECT trade_id,fill_id FROM journal_execution_keys "
                                "WHERE category=? AND source_key=?",(trade["category"],source_key))
        if key:
            old = next(r["data"] for r in self.history(key["trade_id"])
                       if r["kind"] == "fill" and r["data"]["fill_id"] == key["fill_id"])
            fields = ("side","executed_at","price","quantity","commission","fees")
            require(key["trade_id"] == trade_id and all(old[k] == fill[k] for k in fields),
                    "duplicate execution identity conflicts; explicit correction required")
            return key["fill_id"],False
        require(not self.storage._one("SELECT 1 FROM journal_execution_keys WHERE fill_id=?",
                                      (fill["fill_id"],)), "duplicate fill ID")
        trade["fills"].append(fill)
        self._require_stops_inside(trade)
        self.storage._db.execute("INSERT INTO journal_execution_keys VALUES(?,?,?,?)",
                                 (trade["category"],source_key,trade_id,fill["fill_id"]))
        self._append(trade_id,"fill",fill)
        return fill["fill_id"],True

    def add_fill(self, trade_id, *, fill_id=None, **fields):
        fid = identifier(fill_id or "fill:"+uuid4().hex)
        f = fill_data(fill_id=fid,provenance={"source":"manual"},**fields)
        with self.storage._transaction():
            return self._add_fill(trade_id,f,"manual:"+fid)[0]

    def correct_fill(self, trade_id, fill_id, *, correction_reason, **fields):
        identifier(correction_reason)
        with self.storage._transaction():
            trade = self._open_trade(trade_id)
            previous = next((f for f in trade["fills"] if f["fill_id"] == fill_id),None)
            require(previous is not None,"unknown fill")
            require((previous.get("provenance") or {}).get("source") != "synthetic_replay",
                    "simulator fills are part of the practice record and cannot be edited")
            allowed = {"side","executed_at","price","quantity","commission","fees","reason"}
            require(bool(fields) and set(fields) <= allowed,"invalid correction fields")
            values = {k:previous[k] for k in allowed}
            values.update(fields)
            f = fill_data(fill_id=fill_id,provenance=previous["provenance"],**values)
            require(f["executed_at"] <= now(),"future execution")
            trade["fills"] = [f if x["fill_id"] == fill_id else x for x in trade["fills"]]
            self._require_stops_inside(trade)
            return self._append(trade_id,"correction",dict(fill_id=fill_id,replacement=f,
                                                           reason=correction_reason))

    def add_note(self, trade_id, *, text, observations=(), attachments=(), setup=None):
        require(isinstance(text,str),"note must be text")
        require(all(x in OBSERVATIONS for x in observations),"unknown observation")
        refs = []
        for ref in attachments:
            identifier(ref)
            require("://" not in ref and not ref.startswith(("\\\\","//")) and
                    ".." not in PurePath(ref).parts and ".." not in PureWindowsPath(ref).parts,
                    "local attachment reference required")
            refs.append(ref)
        require(setup is None or isinstance(setup,str),"setup must be text")
        with self.storage._transaction():
            self._open_trade(trade_id)
            return self._append(trade_id,"note",dict(text=text,observations=list(observations),
                                attachments=refs,setup=setup,origin="user_supplied"))

    def add_stop(self, trade_id, *, changed_at, stop, reason=None):
        at = time_utc(changed_at)
        require(at <= now(),"future stop change")
        require(reason is None or isinstance(reason,str),"reason must be text")
        with self.storage._transaction():
            t = self._open_trade(trade_id)
            require(t["category"] != "hypothetical","hypothetical setup has no actual stop adjustment")
            require(t["metrics"]["entry_at"] is not None and at >= t["metrics"]["entry_at"] and
                    (t["metrics"]["exit_at"] is None or at <= t["metrics"]["exit_at"]),
                    "stop change outside holding interval")
            require(not t["stops"] or at >= t["stops"][-1]["changed_at"],"stop time regressed")
            return self._append(trade_id,"stop",dict(changed_at=at,stop=decimal(stop,tick=True,positive=True),
                                                    reason=reason,origin="user_supplied"))

    def amend(self, trade_id, *, reason, **changes):
        """Audited edit. Changed plan prices lose their before-entry claim."""
        plan_keys = {"planned_entry","planned_stop","planned_quantity","planned_targets"}
        allowed = plan_keys|{"setup","reasoning","account","context","strategy_context"}
        require(_text(reason,"reason") is not None, "edit reason required")
        require(bool(changes) and set(changes) <= allowed, "invalid edit fields")
        with self.storage._transaction():
            t = self._open_trade(trade_id)
            out = {}
            for key in ("setup","reasoning"):
                if key in changes:
                    out[key] = _text(changes[key],key)
            if "account" in changes:
                out["account"] = account_label(changes["account"])
            if "context" in changes:
                out["context"] = context_data(changes["context"])
            if "strategy_context" in changes:
                out["strategy_context"] = strategy_data(changes["strategy_context"])
            if plan_keys & set(changes):
                require(t["category"] != "replay", "simulator plans cannot be edited")
                old = t["plan"]
                def pick(key, name):
                    return changes[key] if key in changes else old[name]
                out["plan"] = plan_data(t["direction"], now(), pick("planned_entry","entry"),
                                        pick("planned_stop","stop"),
                                        pick("planned_quantity","quantity"),
                                        pick("planned_targets","targets") or ())
                out.setdefault("original_plan", t.get("original_plan") or old)
            return self._append(trade_id,"amend",dict(changes=out,reason=reason.strip()))

    def review(self, trade_id, *, rules):
        """User's own yes/no/not-sure answer per trading rule; latest answer wins."""
        require(isinstance(rules,list) and 0 < len(rules) <= 30, "1 to 30 rules required")
        out = []
        for item in rules:
            require(isinstance(item,dict) and set(item) == {"rule","followed"}
                    and item["followed"] in (True,False,None), "rule and followed required")
            name = _text(item["rule"],"rule",120)
            require(name is not None and name not in [r["rule"] for r in out],
                    "rules need distinct names")
            out.append(dict(rule=name,followed=item["followed"]))
        with self.storage._transaction():
            self._open_trade(trade_id)
            return self._append(trade_id,"review",dict(rules=out,origin="user_supplied"))

    def void_fill(self, trade_id, fill_id, *, reason):
        require(_text(reason,"reason") is not None, "void reason required")
        with self.storage._transaction():
            t = self._open_trade(trade_id)
            previous = next((f for f in t["fills"] if f["fill_id"] == fill_id),None)
            require(previous is not None,"unknown fill")
            require((previous.get("provenance") or {}).get("source") != "synthetic_replay",
                    "simulator fills are part of the practice record and cannot be removed")
            t["fills"] = [f for f in t["fills"] if f["fill_id"] != fill_id]
            self._require_stops_inside(t)
            return self._append(trade_id,"void_fill",dict(fill_id=fill_id,reason=reason.strip()))

    def void(self, trade_id, *, reason):
        """Hide a mistaken record from lists and analytics. History is retained."""
        require(_text(reason,"reason") is not None, "void reason required")
        with self.storage._transaction():
            self._open_trade(trade_id)
            return self._append(trade_id,"void",dict(reason=reason.strip()))

    def audit(self, trade_id):
        """Edit history without raw imported file content."""
        out = []
        for rec in self.history(trade_id):
            data = dict(rec["data"])
            for holder in (data, data.get("replacement")):
                if isinstance(holder,dict) and isinstance(holder.get("provenance"),dict):
                    holder["provenance"] = {k:v for k,v in holder["provenance"].items() if k != "raw"}
            out.append(dict(kind=rec["kind"],recorded_at=rec["recorded_at"],data=data))
        return out

    def associate(self, trade_id, *, decision_id, decision_at, session_id=None, snapshot_id=None):
        """Explicit association, not a claim the user saw the snapshot."""
        at = time_utc(decision_at)
        require(at <= now(),"future decision")
        with self.storage._transaction():
            t = self.get(trade_id)
            actions = {f["fill_id"]:f["executed_at"] for f in t["fills"]}
            actions.update({s["record_id"]:s["changed_at"] for s in t["stops"]})
            actions["plan"] = t["plan"]["planned_at"]
            require(decision_id in actions,"unknown decision")
            require(actions[decision_id] is not None and at <= actions[decision_id],
                    "decision time missing or after action")
            require((session_id is None) == (snapshot_id is None),"both snapshot references required")
            result = dict(decision_id=decision_id,decision_at=at,status="unavailable",
                          session_id=None,snapshot_id=None,snapshot_digest=None,
                          analysis_origin=None)
            if snapshot_id is not None:
                # Public reader checks publication-event visibility and digest.
                candidates = self.storage.snapshots_at(session_id,at)
                s = next((x for x in candidates if x["snapshot_id"] == snapshot_id),None)
                require(s is not None,"snapshot missing or not available at decision time")
                a,b = s["instrument"],t["instrument"]
                require(all(a[k] == b[k] for k in ("contract_id","contract_name","rollover_id",
                                                  "tick_size","point_multiplier","currency")),
                        "snapshot contract mismatch")
                origin = s["provenance"]["analysis_origin"]
                require(origin != "engine_reconstructed","reconstructed analysis is not decision-time evidence")
                if t["category"] == "actual":
                    require(origin == "engine_recorded" and a["data_source"] != "synthetic" and
                            a["metadata_verified"],"actual trade requires original verified recorded analysis")
                result.update(status="available",session_id=session_id,snapshot_id=snapshot_id,
                              snapshot_digest=digest(s),analysis_origin=origin)
            return self._append(trade_id,"decision",result)

    def decision_snapshot(self, trade_id, decision_id, *, cutoff_utc=None):
        d = self.get(trade_id,cutoff_utc=cutoff_utc)["decisions"].get(decision_id)
        if not d or d["status"] == "unavailable":
            return None
        s = next((x for x in self.storage.snapshots_at(d["session_id"],d["decision_at"])
                  if x["snapshot_id"] == d["snapshot_id"]),None)
        require(s is not None and digest(s) == d["snapshot_digest"],"decision evidence integrity mismatch")
        return s
