"""MVP3 workbench adapter: authoritative journal/analytics, no provider or order APIs.

The modular host can mount this adapter without modifying MVP1/MVP2 engines.
Synthetic replay trades and explicitly verified manual actual records stay separate.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock

from src import journal_transfer
from src.journal_csv import preview_csv, import_csv
from src.journal_ingest import ingest_csv
from src.performance_analytics import DIMENSIONS, PerformanceAnalytics
from src.session_storage import SessionStorage
from src.trading_journal import CATEGORIES, TradingJournal, manual_instrument

SYNTHETIC_MNQ = {
    "symbol": "MNQ", "contract_id": "SYNTH:MNQ:MVP3",
    "contract_name": "MNQZ26", "tick_size": 0.25, "tick_value": 0.5,
    "point_multiplier": 2, "currency": "USD", "rollover_id": "synthetic-mvp3",
    "data_source": "synthetic", "metadata_verified": False,
}
GROUPS = ("setup", "direction", "trading_date", "time_of_day", "day_of_week",
          "clock_session", "session", "account", "symbol", "confirmation_status",
          "adherence", "rule_adherence", "observation", "strategy_provider")
FILTERS = ("date_from", "date_to", "account", "symbol", "setup", "direction",
           "session", "clock_session", "rule_adherence")
PERIODS = ("day", "week", "month")
assert set(GROUPS) <= set(DIMENSIONS)
MAX_CSV_BYTES = 1_000_000


class Workbench:
    """One local SessionStorage writer. Default is disposable, never provider-enabled."""

    def __init__(self, directory=None):
        self._temp = TemporaryDirectory(prefix="mnq-mvp3-") if directory is None else None
        self.directory = Path(self._temp.name if self._temp else directory)
        self._lock = RLock()
        self.storage = SessionStorage(self.directory)
        self.journal = TradingJournal(self.storage)
        self.analytics = PerformanceAnalytics(self.journal)

    def close(self):
        with self._lock:
            self.storage.close()
            if self._temp:
                self._temp.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    @staticmethod
    def cutoff():
        return datetime.now(timezone.utc).isoformat()

    def _trade_view(self, trade_id):
        """Public projection: no raw imported rows, provenance or snapshot references."""
        t = self.journal.get(trade_id)
        entry = t["metrics"]["entry_at"]
        return {"trade_id": t["trade_id"], "category": t["category"],
                "direction": t["direction"], "setup": t["setup"],
                "account": t["account"], "context": t["context"],
                "strategy_context": t["strategy_context"], "reasoning": t["reasoning"],
                "symbol": t["instrument"]["symbol"],
                "contract": t["instrument"]["contract_name"],
                "plan": t["plan"], "metrics": t["metrics"], "entry_at": entry,
                "voided": t["voided"], "rules": t["review"]["rules"] if t["review"] else [],
                "edits": len(t["amendments"]) + len(t["corrections"]) + len(t["voided_fills"]),
                "stops": [{k: x.get(k) for k in ("changed_at", "stop", "reason")} for x in t["stops"]],
                "fills": [dict({k: f.get(k) for k in
                                ("fill_id", "side", "executed_at", "price", "quantity",
                                 "commission", "fees", "reason")},
                               simulated=(f.get("provenance") or {}).get("source") == "synthetic_replay")
                          for f in t["fills"]],
                "notes": [{"text": n["text"], "observations": n["observations"]}
                          for n in t["notes"]]}

    @staticmethod
    def _instrument(category, payload):
        name = payload.get("contract_name")
        if payload.get("instrument") is not None and category in ("actual", "practice"):
            instrument = payload["instrument"]
            if category == "actual" and instrument.get("data_source") == "synthetic":
                raise ValueError("actual trades cannot use synthetic metadata")
            return instrument
        if name:
            return manual_instrument(name, verified=payload.get("verified") is True,
                                     synthetic=category in ("replay", "hypothetical"))
        if category == "actual":
            raise ValueError("actual trades need a contract name and your verification")
        return SYNTHETIC_MNQ

    def create(self, payload):
        category = payload["category"]
        if category not in CATEGORIES:
            raise ValueError("explicit category required")
        instrument = self._instrument(category, payload)
        with self._lock:
            tid = self.journal.create(
                category=category, instrument=instrument, direction=payload["direction"],
                setup=payload.get("setup"), planned_at=payload.get("planned_at"),
                planned_entry=payload.get("planned_entry"), planned_stop=payload.get("planned_stop"),
                planned_quantity=payload.get("planned_quantity"),
                planned_targets=payload.get("planned_targets") or [],
                reasoning=payload.get("reasoning"), account=payload.get("account"),
                context=payload.get("context"), strategy_context=payload.get("strategy_context"),
            )
            return self._trade_view(tid)

    def fill(self, payload):
        with self._lock:
            tid = payload["trade_id"]
            fields = {k: payload[k] for k in ("side", "quantity", "price", "executed_at")
                      if k in payload}
            for key in ("commission", "fees", "reason", "fill_id"):
                if key in payload:
                    fields[key] = payload[key]
            self.journal.add_fill(tid, **fields)
            return self._trade_view(tid)

    def note(self, payload):
        with self._lock:
            tid = payload["trade_id"]
            self.journal.add_note(tid, text=payload["text"],
                                  observations=payload.get("observations", []),
                                  setup=payload.get("setup"))
            return self._trade_view(tid)

    def stop(self, payload):
        with self._lock:
            tid = payload["trade_id"]
            self.journal.add_stop(tid, changed_at=payload["changed_at"],
                                  stop=payload["stop"], reason=payload.get("reason"))
            return self._trade_view(tid)

    def edit(self, action, payload):
        with self._lock:
            tid = payload["trade_id"]
            if action == "amend":
                self.journal.amend(tid, reason=payload["reason"], **payload["changes"])
            elif action == "review":
                self.journal.review(tid, rules=payload["rules"])
            elif action == "void":
                self.journal.void(tid, reason=payload["reason"])
            elif action == "void-fill":
                self.journal.void_fill(tid, payload["fill_id"], reason=payload["reason"])
            elif action == "correct-fill":
                self.journal.correct_fill(tid, payload["fill_id"],
                                          correction_reason=payload["reason"], **payload["changes"])
            else:
                raise ValueError("unsupported edit")
            return self._trade_view(tid)

    def detail(self, trade_id):
        with self._lock:
            return {"trade": self._trade_view(trade_id), "history": self.journal.audit(trade_id)}

    def ingest(self, payload, *, commit=False):
        with self._lock:
            raw = payload["csv"]
            if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_CSV_BYTES:
                raise ValueError("CSV must be UTF-8 text under 1 MB")
            options = {k: payload[k] for k in ("category", "source", "account", "zone",
                       "timestamp_format", "mapping", "delimiter", "setup", "verified",
                       "synthetic") if k in payload}
            return ingest_csv(self.journal, raw.encode("utf-8"), commit=commit, **options)

    def export(self, form, category=None):
        with self._lock:
            if form == "csv":
                return {"filename": "journal-%s.csv" % category,
                        "content": journal_transfer.export_csv(self.journal, category)}
            if form == "json":
                return {"filename": "journal-history.json", "content": json.dumps(
                    journal_transfer.export_journal(self.journal), indent=1, allow_nan=False)}
            raise ValueError("export format must be csv or json")

    def backup(self):
        with self._lock:
            result = journal_transfer.backup(self.storage)
            # Report the file name only; the folder is documented and never echoed.
            return {"file": Path(result["path"]).name, "trades": result["trades"],
                    "records": result["records"], "sha256": result["sha256"]}

    def replay_sessions(self):
        from src.market_replay import MarketReplay
        with self._lock:
            return [{"session_id": s["session_id"], "contract": s["instrument"]["contract_name"],
                     "opened_at": s["opened_at"]} for s in MarketReplay.sessions(self.storage)]

    def start_replay(self, session_id, *, start=None, commission=None, fees=None):
        from src.blind_practice import BlindPractice
        with self._lock:
            self._practice = BlindPractice(
                self.storage, session_id, start=start,
                commission_per_contract=commission, fee_per_contract=fees)
            return self._practice_view()

    def resume_replay(self, attempt_id):
        from src.blind_practice import BlindPractice
        with self._lock:
            self._practice = BlindPractice(self.storage, attempt_id=attempt_id)
            return self._practice_view()

    def _practice_view(self):
        if not hasattr(self, "_practice") or self._practice is None:
            return None
        v = self._practice.view()
        # Suppress embedded raw journal fill provenance in blind and guided views.
        if v.get("practice") and v["practice"].get("trade"):
            v["practice"]["trade"] = self._trade_view(v["practice"]["trade"]["trade_id"])
        return v

    def practice_view(self):
        with self._lock:
            return self._practice_view()

    def replay_action(self, payload):
        with self._lock:
            if not hasattr(self, "_practice") or self._practice is None:
                raise ValueError("start or resume a replay first")
            p = self._practice
            action = payload["action"]
            if action == "step":
                p.step_candle()
            elif action == "event":
                p.step_event()
            elif action == "reset":
                p.reset()
            elif action == "seek":
                p.seek(payload["at"])
            elif action == "timeframe":
                p.set_timeframe(payload["timeframe"])
            elif action == "mode":
                p.set_mode(payload["mode"])
            elif action == "reveal":
                p.reveal_analysis()
            elif action == "plan":
                p.create_trade(direction=payload["direction"], entry=payload["entry"],
                               stop=payload["stop"], size=payload["size"],
                               targets=[(t["price"], t["quantity"]) for t in payload.get("targets", [])],
                               setup=payload.get("setup"), reasoning=payload.get("reasoning", ""))
            elif action == "order":
                p.submit(size=payload["size"], kind=payload.get("kind", "market"),
                         limit=payload.get("limit"), exit=payload.get("exit", False),
                         reasoning=payload.get("reasoning", ""))
            elif action == "cancel":
                p.cancel(payload["order_id"])
            elif action == "stop":
                p.adjust_stop(payload["stop"], reasoning=payload.get("reasoning", ""))
            elif action == "note":
                p.note(payload["text"], observations=payload.get("observations", []))
            elif action == "new":
                self._practice = p.new_attempt(start=payload.get("start"))
            elif action == "review":
                p.set_mode("review")
            else:
                raise ValueError("unsupported practice action")
            return self._practice_view()

    def csv(self, payload, *, commit=False):
        with self._lock:
            raw = payload["csv"]
            if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_CSV_BYTES:
                raise ValueError("CSV must be UTF-8 text under 1 MB")
            options = {k: payload[k] for k in ("mapping", "source", "scope", "zone",
                        "side_mapping", "timestamp_format", "delimiter") if k in payload}
            result = (import_csv if commit else preview_csv)(
                self.journal, payload["trade_id"], raw.encode("utf-8"), **options)
            # Preview includes raw CSV provenance; never return this over HTTP.
            return {"errors": result["errors"],
                    "counts": {status: sum(row["status"] == status for row in result["rows"])
                               for status in ("new", "imported", "duplicate", "invalid")},
                    "committed": commit and not bool(result["errors"])}

    def state(self, category="replay", group_by=None, filters=None, period=None):
        if category not in CATEGORIES:
            raise ValueError("invalid category")
        if group_by is not None and group_by not in GROUPS:
            raise ValueError("unsupported grouping dimension")
        if period is not None and period not in PERIODS:
            raise ValueError("period must be day, week or month")
        filters = {k: v for k, v in (filters or {}).items() if v}
        if set(filters) - set(FILTERS):
            raise ValueError("unsupported filter")
        with self._lock:
            cutoff = self.cutoff()
            report = self.analytics.report(category=category, cutoff_utc=cutoff,
                                           group_by=group_by, filters=filters)
            # Public projection strips internal decision references, instrument
            # metadata from raw source CSV, and per-fill provenance.
            report["rows"] = [{
                "trade_id": r["trade_id"], "category": r["category"],
                "dimensions": r["dimensions"], "metrics": r["metrics"],
                "execution": r["execution"], "excursion": r["excursion"],
                "observation_counts": r["observation_counts"],
                "has_user_note": r["has_user_note"],
                "user_reported_followed_plan": r["user_reported_followed_plan"],
                "realized_events": r["realized_events"],
                "rules": r["rules"], "reward_risk": r["reward_risk"],
            } for r in report["rows"]]
            shown = {r["trade_id"] for r in report["rows"]}
            every = self.journal.list(category=category, include_voided=True)
            periods = []
            if period is not None:
                periods = [{"period": p["period"], "summary": p["summary"]} for p in
                           self.analytics.longitudinal(category=category, cutoff_utc=cutoff,
                                                       period=period, filters=filters)["periods"]]
            return {"category": category, "cutoff": cutoff, "filters": filters,
                    "trades": [self._trade_view(t["trade_id"]) for t in every
                               if t["trade_id"] in shown],
                    "accounts": sorted({t["account"] for t in every if t["account"]}),
                    "setups": sorted({t["setup"] for t in every if t["setup"]}),
                    "voided_count": sum(t["voided"] is not None for t in every),
                    "report": report, "period": period, "periods": periods,
                    "persistence": "local" if self._temp is None else "disposable",
                    "safety": {"provider_enabled": False, "orders_enabled": False,
                               "actual_provider_recording_enabled": False}}
