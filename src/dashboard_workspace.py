"""Local historical workspace adapter. No brokerage or independent practice routes."""
from datetime import date
from decimal import localcontext
from threading import Lock, BoundedSemaphore
import sqlite3
from typing import Literal, Optional
from uuid import uuid4
from hashlib import sha256
import json
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, conint, StrictStr
from src.session_storage import SessionStorage, RecordingError, stamp, now
from src.trading_journal import TradingJournal, OBSERVATIONS
from src.journal_csv import preview_csv, import_csv
from src.live_contracts import validate_instrument
from src.performance_analytics import PerformanceAnalytics, summarize, trading_date
from src.trading_coach import RULES
from src.live_contracts import canonical_bytes,digest
from src.market_replay import MarketReplay
from src.dashboard_projections import JournalPage,JournalDetail,AnalyticsProjection,ReplayProjection

Category = Literal["actual", "hypothetical", "replay"]
Frame = Literal["1m", "5m", "15m", "30m", "1h", "4h"]
router = APIRouter(prefix="/api/workspace")


class Envelope(BaseModel):
    cutoff_utc: Optional[str] = None
    category: Optional[Category] = None
    data: dict


class JournalEnvelope(Envelope):
    data:JournalPage

class JournalDetailEnvelope(Envelope):
    data:JournalDetail

class AnalyticsEnvelope(Envelope):
    data:AnalyticsProjection

class GuidedEnvelope(Envelope):
    data:ReplayProjection

class ExecutionMarker(BaseModel):
    trade_id: str
    fill_id: str
    executed_at: str
    side: Literal["buy","sell"]
    quantity: int
    price: str
    category: Category
    snapshot_id: str


class TimelineEvent(BaseModel):
    sequence: int
    available_at_utc: str
    kind: str
    snapshot_id: Optional[str] = None


class SessionPayload(BaseModel):
    session: dict
    candles: list[dict]
    candle_count: int
    snapshot: Optional[dict]
    timeline: list[TimelineEvent]
    event_count: int
    through_sequence: Optional[int]
    gaps: list[dict]
    markers: list[ExecutionMarker]
    associated_notes: list[dict]
    performance: Optional[dict]
    label: str


class SessionEnvelope(Envelope):
    data: SessionPayload


class GuidedCommand(BaseModel):
    action: Literal["start", "play", "pause", "step", "seek", "reset", "speed", "timeframe", "advance"]
    session_id: Optional[str] = Field(default=None, max_length=200)
    cursor_utc: Optional[str] = Field(default=None, max_length=64)
    timeframe: Optional[Frame] = None
    speed: Optional[float] = Field(default=None, gt=0, le=100)
    elapsed_seconds: Optional[float] = Field(default=None, ge=0, le=2)

    class Config:
        extra = "forbid"


def cutoff(value):
    try:
        value = stamp(value)
        if value > now():
            raise ValueError("future")
        return value
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(422, "Explicit UTC cutoff at or before now required")


class Workspace:
    """Single application-owned store, not another ledger. Read/report only."""
    def __init__(self, directory, *, demo=False, instrument_source=None):
        self.store = SessionStorage(directory)
        self.demo = demo
        self.instrument_source = instrument_source
        self.csv_preview = None
        self.recording_status = 'disabled'
        self.slots = BoundedSemaphore(2)
        self.replay_lock = Lock()
        self.replay = None
        try:
            if self.store._one("SELECT name FROM sqlite_master WHERE type='table' AND name='isolated_practice_v1'"):
                raise ValueError("Dedicated practice database cannot be opened by normal workspace")
            with self.store._transaction():
                self.store._db.execute('CREATE TABLE IF NOT EXISTS dashboard_preferences_v1 (id INTEGER PRIMARY KEY CHECK(id=1),payload BLOB NOT NULL,digest TEXT NOT NULL)')
            self.journal = TradingJournal(self.store)
            self.analytics = PerformanceAnalytics(self.journal)
            from src.trading_coach import TradingCoach
            self.coach = TradingCoach(self.journal)
            if demo:
                self.seed()
        except Exception:
            self.store.close()
            raise

    def close(self):
        self.store.close()

    def seed(self):
        # Opt-in disposable synthetic workspace, never seed a real journal.
        from examples.live_first_market_replay import populate, at
        sessions = self.store.sessions_at(now())
        if any(s["instrument"]["data_source"] != "synthetic" for s in sessions):
            raise ValueError("Demo requires a dedicated synthetic directory")
        trades = self.journal.list(category="replay")
        hypothetical = self.journal.list(category="hypothetical")
        if self.journal.list(category="actual") or any(t["instrument"]["data_source"]!="synthetic" for t in trades+hypothetical):
            raise ValueError("Demo requires a dedicated synthetic directory")
        if sessions:
            if not any(t["trade_id"] == "dashboard-demo-trade" for t in trades):
                raise ValueError("Existing or incomplete demo; use a new private directory")
            return
        if trades or hypothetical:
            raise ValueError("Demo requires an empty directory")
        sid = populate(self.store)
        s = self.store.latest_snapshot_at(sid, at(0))
        if s is None:
            raise ValueError("Synthetic snapshot unavailable")
        t = self.journal.create(category="replay", instrument=s["instrument"],
            direction="long", trade_id="dashboard-demo-trade", planned_at=at(0),
            planned_entry=20004, planned_stop=19990, planned_quantity=2,
            planned_targets=[20010, 20012], setup="sweep_retest",
            reasoning="Synthetic manual example; not an independent practice attempt")
        first=self.journal.add_fill(t, side="buy", quantity=2, executed_at=at(60),
                              price=20005, commission="0.50", fees="0.20")
        self.journal.associate(t,decision_id=first,decision_at=at(0),session_id=sid,snapshot_id=s["snapshot_id"])
        self.journal.add_fill(t, side="sell", quantity=1, executed_at=at(120),
                              price=20007, commission="0.25", fees="0.10")
        self.journal.add_fill(t, side="sell", quantity=1, executed_at=at(180),
                              price=20012, commission="0.25", fees="0.10")
        self.journal.add_note(t, text="Synthetic manual example; no brokerage executions",
                              observations=["followed_plan"])

    def call(self, fn):
        if not self.slots.acquire(blocking=False):
            raise HTTPException(503, "Historical workspace busy; retry")
        try:
            return fn()
        except HTTPException:
            raise
        except (sqlite3.Error, RecordingError):
            raise HTTPException(503, "Local storage unavailable or integrity check failed")
        except (ValueError, TypeError, KeyError):
            raise HTTPException(422, "Request rejected by historical engine")
        finally:
            self.slots.release()

    def preferences(self):
        with self.store._mutex:
            row=self.store._one("SELECT payload,digest FROM dashboard_preferences_v1 WHERE id=1")
            if row is None: return Preferences().dict()
            value=json.loads(row["payload"])
            if digest(value)!=row["digest"]: raise RecordingError("Preference integrity mismatch")
            return Preferences(**value).dict()

    def save_preferences(self,prefs):
        value=prefs.dict()
        with self.store._transaction():
            self.store._db.execute("INSERT INTO dashboard_preferences_v1 VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,digest=excluded.digest",
                                   (canonical_bytes(value),digest(value)))
        return value

    def budget(self, category=None, session_id=None):
        # Reject oversized projections rather than silently truncate financial
        # totals or hold the recorder lock indefinitely. Pinned SQL read seam.
        with self.store._mutex:
            if category is not None:
                n=self.store._one("SELECT count(*) FROM (SELECT 1 FROM journal_trades WHERE category=? LIMIT 1001)",(category,))[0]
                m=self.store._one("SELECT count(*) FROM (SELECT 1 FROM journal_records JOIN journal_trades USING(trade_id) WHERE category=? LIMIT 20001)",(category,))[0]
                if n>1000 or m>20000:
                    raise HTTPException(413,"Journal report budget exceeded; offline partitioning required")
            if session_id is not None:
                n=self.store._one("SELECT count(*) FROM (SELECT 1 FROM events WHERE session_id=? LIMIT 20001)",(session_id,))[0]
                if n>20000:
                    raise HTTPException(413,"Recording exceeds interactive event budget")

    def trade(self, trade_id, category, at):
        with self.store._mutex:
            trade = self.journal.get(trade_id, cutoff_utc=at)
            if trade["category"] != category:
                raise HTTPException(404, "Trade unavailable in selected category")
            return trade

    def guided(self, cmd):
        # Explicitly assisted historical inspection. No blind or execution
        # capability is exposed until server-wide visibility isolation exists.
        with self.replay_lock:
            if cmd.action == "start":
                if not cmd.session_id:
                    raise HTTPException(422, "Session required")
                self.budget(session_id=cmd.session_id)
                self.replay = MarketReplay(self.store, cmd.session_id, mode="guided",
                                           timeframe=cmd.timeframe or self.preferences()["default_timeframe"])
                self.replay.set_speed(self.preferences()["replay_speed"])
            else:
                r = self.replay
                if r is None:
                    raise HTTPException(409, "Start guided replay first")
                if cmd.action == "play": r.play()
                elif cmd.action == "pause": r.pause()
                elif cmd.action == "step": r.step_candle()
                elif cmd.action == "reset": r.reset()
                elif cmd.action == "seek":
                    if cmd.cursor_utc is None: raise HTTPException(422, "Cursor required")
                    r.seek(cutoff(cmd.cursor_utc))
                elif cmd.action == "speed":
                    if cmd.speed is None: raise HTTPException(422, "Speed required")
                    r.set_speed(cmd.speed)
                elif cmd.action == "timeframe":
                    if cmd.timeframe is None: raise HTTPException(422, "Timeframe required")
                    r.set_timeframe(cmd.timeframe)
                elif cmd.action == "advance":
                    if cmd.elapsed_seconds is None: raise HTTPException(422, "Elapsed time required")
                    r.advance(cmd.elapsed_seconds)
            result = self.replay.view()
            result["candles"] = result["candles"][-240:]
            return result


def workspace(request):
    w = getattr(request.app.state, "workspace", None)
    if w is None:
        raise HTTPException(503, "Historical workspace is not configured or storage unavailable")
    return w


@router.get("/status", response_model=Envelope)
def status(request: Request):
    w = getattr(request.app.state, "workspace", None)
    return Envelope(data={"available": w is not None, "demo": bool(w and w.demo),
        "journal_write": w is not None, "observation_tags": list(OBSERVATIONS), "guided_replay": w is not None,
        "blind_practice": False, "provider_retention": False, "external_ai": False,
        "recording_status":w.recording_status if w else "disabled",
        "reason": None if w else "Configure a private local workspace directory"})


@router.get("/journal", response_model=JournalEnvelope)
def journal(request: Request, category: Category, cutoff_utc: str,
            offset: int = Query(0, ge=0, le=100000), limit: int = Query(25, ge=1, le=100),
            date_from:Optional[date]=None,date_to:Optional[date]=None,
            direction:Optional[Literal["long","short"]]=None,setup:Optional[str]=Query(None,max_length=100)):
    w, at = workspace(request), cutoff(cutoff_utc)
    if date_from and date_to and date_from>date_to: raise HTTPException(422,"Invalid date range")
    def run():
        with w.store._mutex:
            w.budget(category=category)
            rows = w.journal.list(category=category, cutoff_utc=at)
            def matches(t):
                when=t["metrics"]["entry_at"] or t["plan"]["planned_at"]
                day=trading_date(when) if when else None
                classification=next((n["setup"] for n in reversed(t["notes"]) if n.get("setup") is not None),t.get("setup"))
                return ((not date_from or day is not None and day>=date_from.isoformat()) and
                        (not date_to or day is not None and day<=date_to.isoformat()) and
                        (not direction or t["direction"]==direction) and
                        (not setup or classification==setup))
            rows=[t for t in rows if matches(t)]
            return {"total": len(rows), "offset": offset, "items": rows[offset:offset+limit]}
    return JournalEnvelope(category=category, cutoff_utc=at, data=w.call(run))


@router.get("/journal/{trade_id}", response_model=JournalDetailEnvelope)
def detail(request: Request, trade_id: str, category: Category, cutoff_utc: str):
    w, at = workspace(request), cutoff(cutoff_utc)
    def run():
        with w.store._mutex:
            w.budget(category=category)
            t = w.trade(trade_id, category, at)
            return {"trade": t, "history": w.journal.history(trade_id, cutoff_utc=at),
                    "decision_snapshots": {k: w.journal.decision_snapshot(trade_id,k,cutoff_utc=at)
                        for k in t["decisions"]}}
    return JournalDetailEnvelope(category=category, cutoff_utc=at, data=w.call(run))


@router.get("/analytics", response_model=AnalyticsEnvelope)
def analytics(request: Request, category: Category, cutoff_utc: str,
              date_from: Optional[date] = None, date_to: Optional[date] = None,
              direction: Optional[Literal["long", "short"]] = None,
              setup: Optional[str] = Query(None, max_length=100),
              observation: Optional[str] = Query(None, max_length=100),
              period: Literal["day", "week", "month"] = "day"):
    w, at = workspace(request), cutoff(cutoff_utc)
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "Invalid date range")
    filters = {k: v.isoformat() if isinstance(v,date) else v for k,v in
               dict(date_from=date_from,date_to=date_to,direction=direction,
                    setup=setup,observation=observation).items() if v is not None}
    def run():
        with w.store._mutex:
            w.budget(category=category)
            report = w.analytics.report(category=category,cutoff_utc=at,filters=filters,group_by="setup")
            series = w.analytics.longitudinal(category=category,cutoff_utc=at,period=period,filters=filters)
            report["row_count"] = len(report["rows"])
            report["rows"] = report["rows"][:100]
            return {"report": report, "series": series}
    return AnalyticsEnvelope(category=category,cutoff_utc=at,data=w.call(run))


@router.get("/sessions", response_model=Envelope)
def sessions(request: Request, cutoff_utc: str,
             offset: int = Query(0, ge=0, le=100000), limit: int = Query(50, ge=1, le=100)):
    w, at = workspace(request), cutoff(cutoff_utc)
    def run():
        with w.store._mutex:
            n=w.store._one("SELECT count(*) FROM (SELECT 1 FROM sessions WHERE opened_at<=? LIMIT 5001)",(at,))[0]
            if n>5000: raise HTTPException(413,"Session index exceeds interactive budget")
            rows = w.store.sessions_at(at)
            return {"total": len(rows), "items": rows[offset:offset+limit]}
    return Envelope(cutoff_utc=at,data=w.call(run))


def session_projection(w,session_id,at,timeframe,category,through_sequence=None):
    with w.store._mutex:
        w.budget(category=category,session_id=session_id)
        session = next((x for x in w.store.sessions_at(at) if x["session_id"]==session_id),None)
        if session is None:
            raise HTTPException(404,"Session not visible at cutoff")
        events=w.store.events_at(session_id,at)
        if through_sequence is not None:
            selected=next((e for e in events if e["sequence"]==through_sequence),None)
            if selected is None or stamp(selected["available_at_utc"])!=at:
                raise HTTPException(422,"Select a recorded event at the exact knowledge cutoff")
            events=[e for e in events if e["sequence"]<=through_sequence]
        bars=w.store.candles_at(session_id,at,timeframe=timeframe,through_sequence=through_sequence)
        snapshots=w.store.snapshots_at(session_id,at,through_sequence=through_sequence)
        visible={x["snapshot_id"] for x in snapshots}
        markers=[]
        notes=[]
        for trade in w.journal.list(category=category,cutoff_utc=at):
            if trade["instrument"]["contract_id"]!=session["instrument"]["contract_id"]: continue
            if any(link.get("session_id")==session_id and link.get("snapshot_id") in visible for link in trade["decisions"].values()):
                notes.append({"trade_id":trade["trade_id"],"category":category,"notes":trade["notes"],"stops":trade["stops"]})
            for fill in trade["fills"]:
                if stamp(fill["executed_at"])>at: continue
                fid=fill["fill_id"]
                link=trade["decisions"].get(fid,{})
                if link.get("session_id")!=session_id or link.get("snapshot_id") not in visible: continue
                evidence=w.journal.decision_snapshot(trade["trade_id"],fid,cutoff_utc=at)
                if evidence is None: continue
                markers.append(ExecutionMarker(trade_id=trade["trade_id"],fill_id=fid,
                    executed_at=fill["executed_at"],side=fill["side"],quantity=fill["quantity"],
                    price=fill["price"],category=category,snapshot_id=evidence["snapshot_id"]))
        # Engine-owned metrics for the explicit first-decision associated cohort.
        # Not cash flows strictly confined to the market session.
        with localcontext() as ctx:
            ctx.prec=34
            rows=[x for x in w.analytics.rows(category=category,cutoff_utc=at)
                  if (x.get("decision_reference") or {}).get("session_id")==session_id
                  and x.get("decision_snapshot_id") in visible]
            perf={"label":"Whole-trade metrics for first-entry decisions explicitly associated with this session; journal knowledge cutoff is wall-clock, not market event sequence.",
                  "summary":summarize(rows),"trade_ids":[x["trade_id"] for x in rows]} if rows else None
        timeline=[TimelineEvent(sequence=e["sequence"],available_at_utc=e["available_at_utc"],
                     kind=e["kind"],snapshot_id=e.get("snapshot_id")) for e in events[-100:]]
        return SessionPayload(session=session,candles=bars[-240:],candle_count=len(bars),
            snapshot=snapshots[-1] if snapshots else None,timeline=timeline,event_count=len(events),
            through_sequence=through_sequence,gaps=w.store.gaps_at(session_id,at,through_sequence=through_sequence),
            markers=markers[-500:],associated_notes=notes[-100:],performance=perf,
            label="Historical inspection at selected knowledge cutoff; not independent practice. Markers require explicit fill-to-snapshot association; unlinked fills are omitted.")


@router.get("/sessions/{session_id}",response_model=SessionEnvelope)
def session(request:Request,session_id:str,cutoff_utc:str,timeframe:Frame="1m",
            category:Category="actual",through_sequence:Optional[int]=Query(None,ge=1)):
    w,at=workspace(request),cutoff(cutoff_utc)
    return SessionEnvelope(cutoff_utc=at,category=category,
        data=w.call(lambda:session_projection(w,session_id,at,timeframe,category,through_sequence)))


class HindsightRequest(BaseModel):
    cursor_utc:str
    horizon_utc:str
    timeframe:Frame="1m"
    category:Category
    confirm:Literal[True]
    class Config:
        extra="forbid"


@router.post("/sessions/{session_id}/hindsight",response_model=SessionEnvelope)
def hindsight(request:Request,session_id:str,body:HindsightRequest):
    same_origin(request)
    w=workspace(request)
    cursor,horizon=cutoff(body.cursor_utc),cutoff(body.horizon_utc)
    if horizon<=cursor: raise HTTPException(422,"Hindsight horizon must be after cursor")
    def run():
        value=session_projection(w,session_id,horizon,body.timeframe,body.category)
        value.label="HINDSIGHT ONLY — later knowledge through explicit horizon; not decision-time evidence"
        return value
    return SessionEnvelope(category=body.category,cutoff_utc=horizon,data=w.call(run))


@router.get("/coach/trade/{trade_id}", response_model=Envelope)
def coach_trade(request: Request, trade_id: str, category: Category, cutoff_utc: str):
    w, at = workspace(request), cutoff(cutoff_utc)
    def run():
        w.budget(category=category)
        return w.coach.trade_review(trade_id,category=category,cutoff_utc=at)
    return Envelope(category=category,cutoff_utc=at,data=w.call(run))


@router.get("/coach/period", response_model=Envelope)
def coach_period(request: Request, category: Category, cutoff_utc: str,
                 period: Literal["day","week","month"], key: str = Query(...,max_length=10)):
    w, at = workspace(request), cutoff(cutoff_utc)
    def run():
        w.budget(category=category)
        return w.coach.period_review(category=category,cutoff_utc=at,period=period,key=key)
    return Envelope(category=category,cutoff_utc=at,data=w.call(run))


@router.post("/guided", response_model=GuidedEnvelope)
def guided(request: Request, command: GuidedCommand):
    # Reject cross-origin browser requests; no CORS or credentialed remote access.
    origin = request.headers.get("origin")
    if origin and origin != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "Same-origin request required")
    w = workspace(request)
    return GuidedEnvelope(data=w.call(lambda:w.guided(command)))


class StrictBody(BaseModel):
    class Config:
        extra = "forbid"


Quantity = conint(strict=True, ge=1, le=1000)


class TradeCreate(StrictBody):
    category: Category
    instrument_key: str = Field(max_length=200)
    direction: Literal["long","short"]
    planned_at: Optional[str] = Field(default=None,max_length=64)
    planned_entry: Optional[StrictStr] = Field(default=None,max_length=40)
    planned_stop: Optional[StrictStr] = Field(default=None,max_length=40)
    planned_quantity: Optional[Quantity] = None
    planned_targets: list[StrictStr] = Field(default_factory=list,max_length=4)
    setup: Optional[str] = Field(default=None,max_length=100)
    reasoning: Optional[str] = Field(default=None,max_length=8000)
    confirm: Literal[True]


class WriteBase(StrictBody):
    category: Category
    expected_record_id: str = Field(max_length=200)
    confirm: Literal[True]


class FillFields(WriteBase):
    side: Literal["buy","sell"]
    quantity: Quantity
    executed_at: str = Field(max_length=64)
    price: StrictStr = Field(max_length=40)
    commission: Optional[StrictStr] = Field(default=None,max_length=40)
    fees: Optional[StrictStr] = Field(default=None,max_length=40)
    reason: Optional[str] = Field(default=None,max_length=8000)


class CorrectionFields(WriteBase):
    correction_reason: str = Field(min_length=1,max_length=8000)
    side: Optional[Literal["buy","sell"]] = None
    quantity: Optional[Quantity] = None
    executed_at: Optional[str] = Field(default=None,max_length=64)
    price: Optional[StrictStr] = Field(default=None,max_length=40)
    commission: Optional[StrictStr] = Field(default=None,max_length=40)
    fees: Optional[StrictStr] = Field(default=None,max_length=40)
    reason: Optional[str] = Field(default=None,max_length=8000)


class StopFields(WriteBase):
    changed_at: str = Field(max_length=64)
    stop: StrictStr = Field(max_length=40)
    reason: Optional[str] = Field(default=None,max_length=8000)


class NoteFields(WriteBase):
    text: str = Field(min_length=1,max_length=8000)
    observations: list[str] = Field(default_factory=list,max_length=20)
    setup: Optional[str] = Field(default=None,max_length=100)


class AssociationFields(WriteBase):
    decision_id: str = Field(max_length=200)
    decision_at: str = Field(max_length=64)
    session_id: Optional[str] = Field(default=None,max_length=200)
    snapshot_id: Optional[str] = Field(default=None,max_length=200)


class CsvFields(StrictBody):
    category: Category
    expected_record_id: str = Field(max_length=200)
    content: str = Field(min_length=1,max_length=1000000)
    mapping: dict[str,str]
    source: str = Field(min_length=1,max_length=100)
    scope: str = Field(min_length=1,max_length=100)
    zone: Optional[str] = Field(default=None,max_length=100)
    timestamp_format: Optional[str] = Field(default=None,max_length=100)
    delimiter: str = Field(default=",",min_length=1,max_length=1)


class CsvConfirm(CsvFields):
    preview_token: str = Field(max_length=100)
    confirm: Literal[True]


def same_origin(request):
    origin = request.headers.get("origin")
    if origin and origin != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "Same-origin request required")


def instruments(w):
    choices = [{"key":s["session_id"],"instrument":validate_instrument(s["instrument"])}
               for s in w.store.sessions_at(now())]
    if w.instrument_source is not None and not w.demo:
        i = w.instrument_source()
        if i is not None:
            i = validate_instrument(i)
            if i["metadata_verified"] and i["data_source"] not in ("synthetic","reconstructed"):
                choices.append({"key":"current-live","instrument":i})
    return choices


def manual_category(w, category, trade_id=None):
    # Simulator-owned flat-to-flat records are read-only here. Synthetic
    # manual replay records are allowed only in the explicitly seeded demo.
    if category == "actual" and w.demo:
        raise HTTPException(403,"Actual journal writes disabled in synthetic demo")
    if category == "replay" and (not w.demo or (trade_id and trade_id.startswith("replay:"))):
        raise HTTPException(403,"Simulator records cannot be edited through manual journal")


def record_revision(w, trade_id, body):
    manual_category(w,body.category,trade_id)
    w.budget(category=body.category)
    t = w.trade(trade_id,body.category,now())
    history = w.journal.history(trade_id)
    if history[-1]["record_id"] != body.expected_record_id:
        raise HTTPException(409,"Journal changed; reload latest revision before saving")
    return t


def mutation(request, trade_id, body, action):
    same_origin(request)
    w = workspace(request)
    def run():
        with w.store._mutex:
            record_revision(w,trade_id,body)
            result = action(w.journal)
            return {"trade_id":trade_id,"record_id":w.journal.history(trade_id)[-1]["record_id"],"action_result_id":result}
    return Envelope(category=body.category,data=w.call(run))


@router.get("/instruments",response_model=Envelope)
def list_instruments(request: Request):
    w = workspace(request)
    return Envelope(data=w.call(lambda:{"items":instruments(w)}))


@router.post("/journal",response_model=Envelope)
def create_trade(request: Request, body: TradeCreate):
    same_origin(request)
    w = workspace(request)
    def run():
        with w.store._mutex:
            manual_category(w,body.category)
            i = next((x["instrument"] for x in instruments(w) if x["key"]==body.instrument_key),None)
            if i is None:
                raise HTTPException(422,"Select available verified or explicitly synthetic contract metadata")
            if body.category=="actual" and (not i["metadata_verified"] or i["data_source"] in ("synthetic","reconstructed")):
                raise HTTPException(422,"Actual trades require verified non-synthetic MNQ metadata")
            if body.category=="replay" and i["data_source"]!="synthetic":
                raise HTTPException(422,"Demo manual replay requires synthetic metadata")
            fields = body.dict(exclude={"confirm","instrument_key"})
            tid = w.journal.create(instrument=i,**fields)
            return {"trade_id":tid,"record_id":w.journal.history(tid)[-1]["record_id"]}
    return Envelope(category=body.category,data=w.call(run))


@router.post("/journal/{trade_id}/fills",response_model=Envelope)
def add_fill(request: Request,trade_id: str,body: FillFields):
    return mutation(request,trade_id,body,lambda j:j.add_fill(trade_id,
        **body.dict(exclude={"category","expected_record_id","confirm"})))


@router.post("/journal/{trade_id}/fills/{fill_id}/correct",response_model=Envelope)
def correct_fill(request: Request,trade_id: str,fill_id: str,body: CorrectionFields):
    return mutation(request,trade_id,body,lambda j:j.correct_fill(trade_id,fill_id,
        **body.dict(exclude={"category","expected_record_id","confirm"},exclude_unset=True)))


@router.post("/journal/{trade_id}/stops",response_model=Envelope)
def add_stop(request: Request,trade_id: str,body: StopFields):
    return mutation(request,trade_id,body,lambda j:j.add_stop(trade_id,
        **body.dict(exclude={"category","expected_record_id","confirm"})))


@router.post("/journal/{trade_id}/notes",response_model=Envelope)
def add_note(request: Request,trade_id: str,body: NoteFields):
    return mutation(request,trade_id,body,lambda j:j.add_note(trade_id,
        **body.dict(exclude={"category","expected_record_id","confirm"})))


@router.post("/journal/{trade_id}/associate",response_model=Envelope)
def associate(request: Request,trade_id: str,body: AssociationFields):
    return mutation(request,trade_id,body,lambda j:j.associate(trade_id,
        **body.dict(exclude={"category","expected_record_id","confirm"})))


def csv_options(body):
    if len(body.content.encode("utf-8"))>1000000: raise HTTPException(413,"CSV exceeds 1 MB UTF-8")
    return body.dict(include={"mapping","source","scope","zone","timestamp_format","delimiter"})


def csv_key(trade_id,body):
    payload=body.dict(exclude={"preview_token","confirm"})
    return sha256(json.dumps([trade_id,payload],sort_keys=True,separators=(",",":")).encode()).hexdigest()


@router.post("/journal/{trade_id}/csv/preview",response_model=Envelope)
def preview(request: Request,trade_id: str,body: CsvFields):
    same_origin(request)
    w=workspace(request)
    def run():
        with w.store._mutex:
            w.csv_preview=None
            record_revision(w,trade_id,body)
            result=preview_csv(w.journal,trade_id,body.content.encode("utf-8"),**csv_options(body))
            token=None
            if not result["errors"]:
                token=uuid4().hex
                w.csv_preview=(token,csv_key(trade_id,body))
            return {"preview":result,"preview_token":token}
    return Envelope(category=body.category,data=w.call(run))


@router.post("/journal/{trade_id}/csv/import",response_model=Envelope)
def csv_import(request: Request,trade_id: str,body: CsvConfirm):
    same_origin(request)
    w=workspace(request)
    def run():
        with w.store._mutex:
            record_revision(w,trade_id,body)
            if w.csv_preview != (body.preview_token,csv_key(trade_id,body)):
                raise HTTPException(409,"Preview exact file and mapping again before confirming")
            w.csv_preview=None
            return {"result":import_csv(w.journal,trade_id,body.content.encode("utf-8"),**csv_options(body))}
    return Envelope(category=body.category,data=w.call(run))


class Preferences(StrictBody):
    default_timeframe: Frame = "1m"
    educational_mode: bool = False
    replay_speed: Literal[1,5,10,20,50,100] = 1


class GoalCommand(StrictBody):
    category: Category
    text: str = Field(min_length=1,max_length=2000)
    rule_id: Optional[str] = Field(default=None,max_length=100)
    observation: Optional[str] = Field(default=None,max_length=100)
    confirm: Literal[True]


class ReviewCommand(StrictBody):
    category: Category
    scope: Literal["trade","day","week","month"]
    subject: str = Field(min_length=1,max_length=200)
    cutoff_utc: str = Field(max_length=64)
    parent_id: Optional[str] = Field(default=None,max_length=200)
    confirm: Literal[True]


@router.get("/preferences",response_model=Envelope)
def preferences(request:Request):
    w=workspace(request)
    return Envelope(data=w.call(w.preferences))


@router.post("/preferences",response_model=Envelope)
def update_preferences(request:Request,body:Preferences):
    same_origin(request)
    w=workspace(request)
    return Envelope(data=w.call(lambda:w.save_preferences(body)))


@router.get("/coach/goals",response_model=Envelope)
def goals(request:Request,category:Category,cutoff_utc:str):
    w,at=workspace(request),cutoff(cutoff_utc)
    def run():
        with w.store._mutex:
            rows=w.store._db.execute("SELECT payload,digest FROM coach_goals WHERE category=? AND recorded_at<=? ORDER BY recorded_at,goal_id LIMIT 101",(category,at)).fetchall()
            if len(rows)>100: raise HTTPException(413,"Goal list exceeds interactive budget")
            items=[]
            for row in rows:
                value=json.loads(row["payload"])
                if digest(value)!=row["digest"]: raise RecordingError("Goal integrity mismatch")
                items.append(value)
            return {"items":items,"rules":list(RULES),"observations":list(OBSERVATIONS)}
    return Envelope(category=category,cutoff_utc=at,data=w.call(run))


@router.post("/coach/goals",response_model=Envelope)
def create_goal(request:Request,body:GoalCommand):
    same_origin(request)
    w=workspace(request)
    return Envelope(category=body.category,data=w.call(lambda:w.coach.define_goal(**body.dict(exclude={"confirm"}))))


@router.post("/coach/reviews",response_model=Envelope)
def save_review(request:Request,body:ReviewCommand):
    same_origin(request)
    w,at=workspace(request),cutoff(body.cutoff_utc)
    def run():
        w.budget(category=body.category)
        fields=body.dict(exclude={"confirm","cutoff_utc"})
        return w.coach.save_review(cutoff_utc=at,**fields)
    return Envelope(category=body.category,cutoff_utc=at,data=w.call(run))


@router.get("/coach/reviews",response_model=Envelope)
def review_history(request:Request,category:Category,scope:Literal["trade","day","week","month"],subject:str,cutoff_utc:str):
    w,at=workspace(request),cutoff(cutoff_utc)
    def run():
        with w.store._mutex:
            records=w.store._db.execute("SELECT review_id FROM coach_reviews WHERE category=? AND scope=? AND subject=? AND generated_at<=? ORDER BY generated_at DESC,review_id DESC LIMIT 100",(category,scope,subject,at)).fetchall()
            return {"items":[{k:v for k,v in w.coach.get_review(row[0],category=category).items() if k!="body"} for row in records]}
    return Envelope(category=category,cutoff_utc=at,data=w.call(run))


@router.get("/coach/reviews/{review_id}",response_model=Envelope)
def review_detail(request:Request,review_id:str,category:Category,cutoff_utc:str):
    w,at=workspace(request),cutoff(cutoff_utc)
    def run():
        review=w.coach.get_review(review_id,category=category)
        if stamp(review["generated_at"])>at: raise HTTPException(404,"Review not visible at cutoff")
        return review
    return Envelope(category=category,cutoff_utc=at,data=w.call(run))


class SyntheticRecorder:
    """Borrowed app-owned writer; synthetic-only, isolated from publication failures."""
    def __init__(self,workspace):
        self.workspace=workspace
        self.last=None
        self.interrupted=False
        workspace.recording_status="enabled"

    def publish(self,bundle):
        if self.workspace.recording_status!="enabled": return
        try:
            if bundle["snapshot"]["instrument"]["data_source"]!="synthetic":
                raise ValueError("Non-synthetic recording forbidden")
            self.workspace.store.publish(bundle)
            snap=bundle["snapshot"]
            self.last=(snap["session_id"],snap["analysis_at_utc"])
            self.interrupted=False
        except Exception:
            # No provider payload or private data in logs/status. A capture
            # failure is explicit and sticky; never silently resume recording.
            self.workspace.recording_status="failed"

    def observe(self,state):
        if self.workspace.recording_status!="enabled" or self.last is None or self.interrupted or state.get("bundle") is not None: return
        try:
            sid,at=self.last
            self.workspace.store.record_gap(sid,start_utc=at,detected_utc=now(),reason="synthetic_runtime_publication_unavailable")
            self.interrupted=True
        except Exception:
            self.workspace.recording_status="failed"

    def close(self):
        # Lifespan, not runtime, owns the database.
        pass


def install_workspace(app):
    app.include_router(router)

    @app.middleware("http")
    async def no_store(request, call_next):
        if request.url.path.startswith("/api/workspace") and request.method=="POST":
            try: length=int(request.headers.get("content-length","-1"))
            except ValueError: length=-1
            if length<0 or length>2500000:
                return JSONResponse({"detail":"Bounded JSON request required"},status_code=413,headers={"Cache-Control":"no-store"})
        response = await call_next(request)
        if request.url.path.startswith("/api/workspace"):
            response.headers["Cache-Control"] = "no-store"
        return response
