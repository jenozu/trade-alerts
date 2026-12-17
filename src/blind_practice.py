"""Local replay practice, using the pinned journal/recorder transaction seam.

Only synthetic data. All fill prices are model outputs, never actual executions.
An uncertain path is a separate record and halts the attempt without a journal fill.
"""
from copy import deepcopy
from decimal import Decimal
from uuid import uuid4

from .live_contracts import canonical_bytes, digest
from .session_storage import decode, stamp
from .trading_journal import (TradingJournal, OBSERVATIONS, decimal, quantity,
                              plan_data, fill_data, instrument_metadata, calculate_metrics)
from .market_replay import MarketReplay, require

D = Decimal


class BlindPractice:
    """One flat-to-flat trade per attempt; create another attempt for new trades."""

    def __init__(self, storage, session_id=None, *, start=None, attempt_id=None,
                 commission_per_contract=None, fee_per_contract=None, slippage_ticks=1,
                 max_fill_per_bar=100):
        self.storage = storage
        self.journal = TradingJournal(storage)
        with storage._transaction():
            db = storage._db
            db.execute("CREATE TABLE IF NOT EXISTS replay_checkpoints_v1("
                       "n INTEGER PRIMARY KEY AUTOINCREMENT, attempt TEXT NOT NULL,"
                       "payload BLOB NOT NULL, digest TEXT NOT NULL)")
            db.execute("CREATE INDEX IF NOT EXISTS replay_attempt_v1 ON replay_checkpoints_v1(attempt,n)")
            for op in ("UPDATE", "DELETE"):
                db.execute(f"CREATE TRIGGER IF NOT EXISTS immutable_replay_v1_{op.lower()} "
                           f"BEFORE {op} ON replay_checkpoints_v1 "
                           "BEGIN SELECT RAISE(ABORT,'immutable replay'); END")
            if attempt_id is not None:
                row = storage._one("SELECT * FROM replay_checkpoints_v1 WHERE attempt=? "
                                   "ORDER BY n DESC LIMIT 1", (attempt_id,))
                require(row is not None, "unknown attempt")
                self._state = decode(row)
                self._checkpoint = row["n"]
                require(session_id is None or session_id == self._state["session"], "attempt/session mismatch")
                self._replay = MarketReplay(storage, self._state["session"], start=self._state["start"])
                require(self._state["dataset"] == self._fingerprint(), "recording changed; start a new attempt")
                self._replay.seek(self._state["cursor"][0], through_sequence=self._state["cursor"][1])
                self._replay.set_mode(self._state["mode"])
                self._replay.set_timeframe(self._state["timeframe"])
                self._replay.set_speed(self._state["speed"])
                self._replay.revealed = self._state["revealed"]
                self._replay.assisted = self._state["assisted"]
                self._replay._future_seen = self._state["hindsight"]
            else:
                require(type(slippage_ticks) is int and slippage_ticks >= 0, "invalid slippage")
                quantity(max_fill_per_bar)
                self._replay = MarketReplay(storage, session_id, start=start)
                r = self._replay
                bars = [c for c in r._candles("1m") if c["completed"]]
                cursor = [r.cursor, r.sequence]
                prior_attempts = db.execute("SELECT c.* FROM replay_checkpoints_v1 c JOIN "
                    "(SELECT min(n) AS first_n FROM replay_checkpoints_v1 GROUP BY attempt) x "
                    "ON c.n=x.first_n").fetchall()
                repeated = any(decode(row)["session"] == session_id for row in prior_attempts)
                self._state = dict(attempt="replay:"+uuid4().hex, session=session_id,
                    dataset=self._fingerprint(), start=r.start, cursor=cursor, highwater=cursor.copy(),
                    mode="blind", timeframe="1m", speed=1.0, revealed=False,
                    assisted=False, hindsight=False, repeat_recording=repeated, trade_id=None, orders=[], targets=[],
                    stop=None, bracket_at=None, decisions=[], ambiguities=[], notes=[],
                    blocked=None, last_close=stamp(bars[-1]["close_utc"]) if bars else None,
                    slippage_ticks=slippage_ticks, cap=max_fill_per_bar,
                    commission=None if commission_per_contract is None else decimal(commission_per_contract),
                    fee=None if fee_per_contract is None else decimal(fee_per_contract))
                self._save("created")
        self._replay._callback = self._moved

    @property
    def attempt_id(self):
        return self._state["attempt"]

    def _fingerprint(self):
        return digest(self._replay._events)

    def _save(self, action):
        s = self._state
        s["action"] = action
        self._checkpoint = self.storage._db.execute("INSERT INTO replay_checkpoints_v1(attempt,payload,digest) VALUES(?,?,?)",
                                 (s["attempt"], canonical_bytes(s), digest(s))).lastrowid

    def _atomic(self, action, fn):
        previous = deepcopy(self._state)
        checkpoint = self._checkpoint
        try:
            with self.storage._transaction():
                row = self.storage._one("SELECT max(n) FROM replay_checkpoints_v1 WHERE attempt=?", (self.attempt_id,))
                require(row[0] == checkpoint, "attempt advanced elsewhere; reopen")
                result = fn()
                self._save(action)
                return result
        except BaseException:
            self._state = previous
            self._checkpoint = checkpoint
            raise

    def _controls(self, action, fn):
        r = self._replay
        def change():
            result = fn()
            self._state.update(mode=r.mode, timeframe=r.timeframe, speed=r.speed,
                revealed=r.revealed, assisted=r.assisted, hindsight=r._future_seen)
            return result
        before = (r.mode,r.timeframe,r.speed,r.revealed,r.assisted,r._future_seen)
        try:
            return self._atomic(action, change)
        except BaseException:
            r.mode,r.timeframe,r.speed,r.revealed,r.assisted,r._future_seen = before
            raise

    def set_mode(self, mode):
        self._controls("mode", lambda: self._replay.set_mode(mode))

    def set_timeframe(self, timeframe):
        self._controls("timeframe", lambda: self._replay.set_timeframe(timeframe))

    def set_speed(self, speed):
        self._controls("speed", lambda: self._replay.set_speed(speed))

    def reveal_analysis(self):
        self._controls("analysis_reveal", self._replay.reveal_analysis)
        return self.view()

    def review(self, *, reveal_future=False, reveal_actual=False):
        result = self._controls("review", lambda: self._replay.review(
            reveal_future=reveal_future, reveal_actual=reveal_actual))
        if reveal_future:
            result["practice_hindsight"] = self._feedback()
        else:
            result["practice_at_cursor"] = self.view()["practice"]
        s = self._state
        result["decision_time_comparison"] = []
        for d in s["decisions"]:
            if not reveal_future and (d["at"],d["sequence"]) > tuple(s["cursor"]):
                continue
            snap = self.storage.latest_snapshot_at(s["session"],d["at"],through_sequence=d["sequence"])
            result["decision_time_comparison"].append(dict(decision=deepcopy(d),
                analysis=snap, label="AVAILABLE AT DECISION — NOT PROOF USER SAW IT"))
        return result

    def play(self):
        self._replay.play()

    def pause(self):
        self._replay.pause()

    def advance(self, seconds):
        self._replay.advance(seconds)
        return self.view()

    def step_event(self):
        self._replay.step_event()
        return self.view()

    def step_candle(self):
        self._replay.step_candle()
        return self.view()

    def seek(self, at, *, through_sequence=None):
        self._replay.seek(at, through_sequence=through_sequence)
        return self.view()

    def reset(self):
        """Read-only rewind, not destructive reset."""
        self._replay.reset()
        return self.view()

    def new_attempt(self, *, start=None):
        """New independent ledger; prior history remains. Previously seen data is hindsight."""
        s = self._state
        other = BlindPractice(self.storage, s["session"], start=start or s["cursor"][0],
            commission_per_contract=s["commission"], fee_per_contract=s["fee"],
            slippage_ticks=s["slippage_ticks"], max_fill_per_bar=s["cap"])
        # A repeated recording is never advertised as genuinely blind.
        other._atomic("repeat_recording", lambda: other._state.update(repeat_recording=True))
        return other

    def _trade(self):
        return self.journal.get(self._state["trade_id"]) if self._state["trade_id"] else None

    def _position(self):
        t = self._trade()
        return t["metrics"]["open_quantity"] if t else 0

    def _editable(self):
        s = self._state
        require(s["cursor"] == s["highwater"], "rewound or reviewing; resume at attempt frontier or create separate attempt")
        require(not s["blocked"], "unresolved execution; create separate attempt")
        require(s["mode"] != "review" and not s["hindsight"], "review/hindsight cannot submit practice decisions")
        require(not self._replay.view()["terminal"] and not self._replay.view()["data_exhausted"],
                "recording ended or exhausted")

    def _decision(self, kind, reasoning):
        require(isinstance(reasoning, str), "reasoning must be text")
        s = self._state
        snap = self._replay._snapshot()
        # Store availability separately from what was shown; do not reveal this
        # reference in an ordinary blind response.
        exposed = s["mode"] != "blind" or s["revealed"]
        d = dict(id=f"{s['attempt']}:decision:{len(s['decisions'])+1}", kind=kind,
            at=s["cursor"][0], sequence=s["cursor"][1], reasoning=reasoning,
            assisted=s["assisted"], analysis_shown=exposed, repeat_recording=s["repeat_recording"],
            snapshot_id=snap["snapshot_id"] if snap else None,
            analysis_origin=snap["provenance"]["analysis_origin"] if snap else None,
            confirmation=snap["setup_state"] if snap else None,
            scenarios=[{"direction": x["direction"], "state": x["state"]}
                       for x in (snap["preferred_scenario"], snap["alternative_scenario"]) if x] if snap else [])
        s["decisions"].append(d)
        return d

    def _associate(self, decision_id, d):
        # Same public journal association shape, but transaction is already
        # owned by the caller. Sequence-aware snapshot was selected above.
        # Reconstructed evidence is never a journal decision-time association.
        s = self._state
        p = dict(decision_id=decision_id, decision_at=d["at"], status="unavailable",
                 session_id=None, snapshot_id=None, snapshot_digest=None, analysis_origin=None)
        if d["snapshot_id"] and d["analysis_origin"] != "engine_reconstructed":
            snap = self.storage.latest_snapshot_at(s["session"], d["at"], through_sequence=d["sequence"])
            require(snap and snap["snapshot_id"] == d["snapshot_id"], "decision evidence changed")
            p.update(status="available", session_id=s["session"], snapshot_id=snap["snapshot_id"],
                     snapshot_digest=digest(snap), analysis_origin=d["analysis_origin"])
        self.journal._append(s["trade_id"], "decision", p)

    def create_trade(self, *, direction, entry, stop, size, targets=(), reasoning="", setup=None):
        self._editable()
        s = self._state
        require(not s["trade_id"], "one flat-to-flat trade per attempt")
        require(direction in ("long","short"), "invalid direction")
        quantity(size)
        entry, stop = decimal(entry,tick=True,positive=True), decimal(stop,tick=True,positive=True)
        ts = [dict(price=decimal(p,tick=True,positive=True), remaining=quantity(q)) for p,q in targets]
        sign = 1 if direction == "long" else -1
        require(sign*(D(entry)-D(stop)) > 0 and all(sign*(D(t["price"])-D(entry)) > 0 for t in ts),
                "invalid stop or target side")
        require(sum(t["remaining"] for t in ts) <= size, "targets exceed planned size")
        require(setup is None or isinstance(setup,str), "setup must be text")
        ts.sort(key=lambda t: sign*D(t["price"]))
        def create():
            d = self._decision("plan",reasoning)
            tid = s["attempt"]+":trade"
            instrument = instrument_metadata(self._replay.instrument,"replay")
            plan = plan_data(direction,d["at"],entry,stop,size,[t["price"] for t in ts])
            self.storage._db.execute("INSERT INTO journal_trades VALUES(?,?)",(tid,"replay"))
            self.journal._append(tid,"create",dict(category="replay",instrument=instrument,
                direction=direction,plan=plan,setup=setup,reasoning=reasoning))
            s.update(trade_id=tid,stop=stop,targets=ts,bracket_at=d["at"])
            self._associate("plan",d)
            return tid
        return self._atomic("plan",create)

    def submit(self, *, size, kind="market", limit=None, exit=False, reasoning=""):
        self._editable()
        s = self._state
        t = self._trade()
        require(t and t["metrics"]["status"] != "closed","no active trade plan")
        quantity(size)
        require(type(exit) is bool and kind in ("market","limit"), "invalid simulated order")
        require((limit is None) == (kind=="market"), "limit price required only for limit orders")
        limit = None if limit is None else decimal(limit,tick=True,positive=True)
        require(not exit or size <= self._position() - sum(o["remaining"] for o in s["orders"] if o["exit"]),
                "exit exceeds open exposure")
        require(not any(o["exit"] != exit for o in s["orders"]), "cancel opposite intent first")
        def submit():
            d = self._decision("exit_order" if exit else "entry_order", reasoning)
            o = dict(id=d["id"], kind=kind, limit=limit, remaining=size, exit=exit, decision=d)
            s["orders"].append(o)
            return o["id"]
        return self._atomic("submit",submit)

    def cancel(self, order_id):
        self._editable()
        require(any(o["id"] == order_id for o in self._state["orders"]), "unknown order")
        self._atomic("cancel",lambda: self._state.update(
            orders=[o for o in self._state["orders"] if o["id"] != order_id]))

    def adjust_stop(self, stop, *, reasoning=""):
        self._editable()
        require(self._position() > 0, "no open position")
        stop = decimal(stop,tick=True,positive=True)
        def change():
            d = self._decision("stop_adjustment", reasoning)
            rid = self.journal._append(self._state["trade_id"],"stop",
                dict(changed_at=d["at"],stop=stop,reason=reasoning,origin="user_supplied"))
            self._associate(rid,d)
            self._state.update(stop=stop,bracket_at=d["at"])
        self._atomic("adjust_stop",change)

    def note(self, text, *, observations=()):
        self._editable()
        require(isinstance(text,str) and all(x in OBSERVATIONS for x in observations), "invalid note")
        def note():
            d = self._decision("note",text)
            n = dict(text=text,observations=list(observations),attachments=[],setup=None,origin="user_supplied")
            self._state["notes"].append(dict(at=d["at"],**n))
            if self._state["trade_id"]:
                self.journal._append(self._state["trade_id"],"note",n)
        self._atomic("note",note)

    def _fill(self, e, q, px, exit, reason, d=None):
        s = self._state
        t = self._trade()
        side = "buy" if (t["direction"] == "long") != exit else "sell"
        fid = f"{s['attempt']}:fill:{len(t['fills'])+1}"
        # Candle close publication is simulation recognition time, not verified intrabar execution time.
        f = fill_data(fill_id=fid, side=side, executed_at=stamp(e["available_at_utc"]),
            price=px, quantity=q, reason=reason,
            commission=None if s["commission"] is None else D(s["commission"])*q,
            fees=None if s["fee"] is None else D(s["fee"])*q,
            provenance=dict(source="synthetic_replay", event_id=e["event_id"], sequence=e["sequence"],
                            assumption=reason, bar_open=e["details"]["candle"]["open_utc"],
                            bar_close=e["details"]["candle"]["close_utc"],
                            decision_id=d["id"] if d else None,
                            submitted_at=d["at"] if d else None,
                            execution_time_model="bar_open" if reason=="market_next_open" else "unknown_intrabar"))
        self.journal._add_fill(s["trade_id"],f,"replay:"+fid)
        if d:
            self._associate(fid,d)
        if self._trade()["metrics"]["status"] == "closed":
            s["orders"] = []
            s["targets"] = []

    def _block(self, e, reason, **assumed):
        self._state["blocked"] = reason
        self._state["ambiguities"].append(dict(label="UNRESOLVED — ASSUMED, NOT A CONFIRMED SIMULATED FILL",
            event_id=e["event_id"], at=stamp(e["available_at_utc"]), reason=reason,
            assumed=assumed or None))

    def _bar(self, e):
        s = self._state
        c = e["details"]["candle"]
        if c["timeframe"] != "1m" or not c["completed"]:
            return
        start,end = stamp(c["open_utc"]),stamp(c["close_utc"])
        last = s["last_close"]
        if last is not None and end <= last:
            # Corrections and late bars never rewrite simulated history.
            return
        active = bool(s["orders"] or self._position())
        s["last_close"] = end
        if active and last is not None and start != last:
            self._block(e,"missing or overlapping base candles")
            return
        if not active or s["blocked"]:
            return
        if last is None and start > s["cursor"][0]:
            self._block(e,"missing initial execution coverage")
            return
        if stamp(e["available_at_utc"]) != end:
            self._block(e,"late completed candle: intrabar execution unavailable")
            return
        t = self._trade()
        sign = 1 if t["direction"] == "long" else -1
        op,hi,lo = (D(str(c[k])) for k in ("open","high","low"))
        slip = D(".25")*s["slippage_ticks"]
        stop = D(s["stop"])
        stop_hit = lo <= stop if sign==1 else hi >= stop
        target_hits = [x for x in s["targets"] if
            (hi > D(x["price"]) if sign==1 else lo < D(x["price"]))]
        adverse_stop = (min(op,stop) if sign==1 else max(op,stop))-sign*slip
        cap = min(s["cap"], c["volume"]) if c["volume"] is not None else 0
        pos = self._position()
        if pos and s["bracket_at"] > start:
            self._block(e,"stop adjustment inside unresolved candle")
            return
        target_touches = any(hi >= D(x["price"]) if sign==1 else lo <= D(x["price"]) for x in s["targets"])
        if pos and stop_hit and target_touches:
            self._block(e,"stop and target both touched", policy="stop_first",
                        assumed_price=str(adverse_stop), assumed_quantity=min(pos,cap))
            return
        if pos and stop_hit:
            # Competing exit orders cannot be sequenced against a stop from OHLC.
            if any(o["decision"]["at"] <= start for o in s["orders"]):
                self._block(e,"pending order versus protective stop ordering",
                            policy="stop_first", assumed_price=str(adverse_stop),
                            assumed_quantity=min(pos,cap))
                return
            if cap:
                self._fill(e,min(pos,cap),adverse_stop,True,"protective_stop")
            if self._position():
                self._block(e,"protective stop remainder unresolved")
            return
        if pos and target_hits and any(o["decision"]["at"] <= start for o in s["orders"]):
            self._block(e,"pending order versus target ordering")
            return
        if pos and target_hits:
            for target in target_hits:
                q = min(self._position(),target["remaining"],cap)
                if q:
                    self._fill(e,q,D(target["price"]),True,"target_penetration")
                    target["remaining"] -= q
                    cap -= q
            s["targets"] = [x for x in s["targets"] if x["remaining"]]
            return
        for o in list(s["orders"]):
            if not cap or o["decision"]["at"] > start:
                continue
            if self._trade()["metrics"]["status"] == "closed":
                break
            side = -sign if o["exit"] else sign
            px = op+side*slip
            if o["kind"] == "limit":
                px = D(o["limit"])
                if not (lo < px if side==1 else hi > px):
                    continue
            q = min(cap,o["remaining"],self._position() if o["exit"] else cap)
            if not q:
                continue
            if not o["exit"] and (stop_hit or target_hits):
                # Even a market entry at the opening observation has unknown
                # bracket ordering if the bar also crosses protection.
                self._block(e,"entry and bracket interaction in same candle",
                            candidate_entry=str(px), candidate_quantity=q,
                            policy="stop_first" if stop_hit else "unresolved",
                            assumed_stop_price=str(adverse_stop) if stop_hit else None)
                return
            self._fill(e,q,px,o["exit"],"market_next_open" if o["kind"]=="market" else "limit_penetration",
                       o["decision"])
            o["remaining"] -= q
            cap -= q
        s["orders"] = [o for o in s["orders"] if o["remaining"]]

    def _moved(self, old, new):
        s = self._state
        def move():
            high = tuple(s["highwater"])
            if new > high and s["mode"] == "review":
                # Reviewing a later cursor exposes market information even without
                # the explicit full-session reveal button. Never resume this attempt.
                s["hindsight"] = True
            if new > high and s["mode"] != "review" and not s["hindsight"]:
                for e in self._replay._after(high,new):
                    if s["blocked"]:
                        break
                    if s["orders"] or self._position():
                        gaps = self.storage.gaps_at(s["session"],e["available_at_utc"],
                                                    through_sequence=e["sequence"])
                        if any(g["detected"] >= high[0] for g in gaps):
                            self._block(e,"recorder recovery gap before execution")
                            break
                    if e["kind"] in ("feed","restart","rollover") and (s["orders"] or self._position()):
                        self._block(e,"feed interruption or contract boundary")
                    elif e["kind"] == "candle":
                        self._bar(e)
                if not s["blocked"] and (s["orders"] or self._position()):
                    gaps = self.storage.gaps_at(s["session"],new[0],through_sequence=new[1])
                    if any(g["detected"] >= high[0] for g in gaps):
                        self._block(dict(event_id=None,available_at_utc=new[0]),"recorder recovery gap")
                s["highwater"] = list(new)
            if new < old:
                s["revealed"] = False
            s["cursor"] = list(new)
        self._atomic("cursor",move)
        self._replay._future_seen = s["hindsight"]

    def _feedback(self):
        s = self._state
        t = self._trade()
        return dict(attempt_id=s["attempt"], repeat_recording=s["repeat_recording"], trade=t, decisions=deepcopy(s["decisions"]),
                    ambiguities=deepcopy(s["ambiguities"]), blocked=s["blocked"],
                    planned_quantity=t["plan"]["quantity"] if t else None,
                    simulated_peak_quantity=t["metrics"]["peak_position_quantity"] if t else None,
                    confirmation_at_entries=[dict(at=d["at"], state=d["confirmation"],
                        direction_match=any(x["direction"]==t["direction"] and x["state"]=="ENTRY VALID"
                                            for x in d["scenarios"]) if t else None)
                        for d in s["decisions"] if d["kind"]=="entry_order"])

    def view(self):
        v = self._replay.view()
        s = self._state
        if s["cursor"] != s["highwater"]:
            v["practice"] = None
            v["practice_read_only"] = True
            return v
        p = self._feedback()
        if v["analysis"] is None:
            # Never leak analysis via journal decision references or metrics feedback.
            for d in p["decisions"]:
                for k in ("snapshot_id","analysis_origin","confirmation","scenarios"):
                    d.pop(k,None)
            if p["trade"]:
                p["trade"]["decisions"] = {}
            p.pop("confirmation_at_entries",None)
        p["orders"] = [{k:v for k,v in o.items() if k!="decision"} for o in s["orders"]]
        p["stop"] = s["stop"]
        p["targets"] = deepcopy(s["targets"])
        p["notes"] = deepcopy(s["notes"])
        v["practice"] = p
        v["practice_read_only"] = bool(s["blocked"] or s["hindsight"] or s["mode"]=="review"
                                      or v["terminal"] or v["data_exhausted"])
        p["execution_incomplete_at_end"] = bool((v["terminal"] or v["data_exhausted"]) and
                                                (s["orders"] or self._position()))
        return v
