"""Local historical workspace adapter. No brokerage or independent practice routes."""
from datetime import date
from threading import Lock, BoundedSemaphore
import sqlite3
from typing import Literal, Optional
from uuid import uuid4
from hashlib import sha256
import json
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field, conint, StrictStr
from src.session_storage import SessionStorage, RecordingError, stamp, now
from src.trading_journal import TradingJournal, OBSERVATIONS
from src.journal_csv import preview_csv, import_csv
from src.live_contracts import validate_instrument
from src.performance_analytics import PerformanceAnalytics
from src.market_replay import MarketReplay

Category = Literal["actual", "hypothetical", "replay"]
Frame = Literal["1m", "5m", "15m", "30m", "1h", "4h"]
router = APIRouter(prefix="/api/workspace")


class Envelope(BaseModel):
    cutoff_utc: Optional[str] = None
    category: Optional[Category] = None
    data: dict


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
        self.slots = BoundedSemaphore(2)
        self.replay_lock = Lock()
        self.replay = None
        try:
            if self.store._one("SELECT name FROM sqlite_master WHERE type='table' AND name='isolated_practice_v1'"):
                raise ValueError("Dedicated practice database cannot be opened by normal workspace")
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
        if self.journal.list(category="actual") or self.journal.list(category="hypothetical"):
            raise ValueError("Demo requires a dedicated synthetic directory")
        trades = self.journal.list(category="replay")
        if sessions:
            if not any(t["trade_id"] == "dashboard-demo-trade" for t in trades):
                raise ValueError("Existing or incomplete demo; use a new private directory")
            return
        if trades:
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
        self.journal.add_fill(t, side="buy", quantity=2, executed_at=at(60),
                              price=20005, commission="0.50", fees="0.20")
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
                self.replay = MarketReplay(self.store, cmd.session_id, mode="guided",
                                           timeframe=cmd.timeframe or "1m")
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
        "reason": None if w else "Configure a private local workspace directory"})


@router.get("/journal", response_model=Envelope)
def journal(request: Request, category: Category, cutoff_utc: str,
            offset: int = Query(0, ge=0, le=100000), limit: int = Query(25, ge=1, le=100)):
    w, at = workspace(request), cutoff(cutoff_utc)
    def run():
        rows = w.journal.list(category=category, cutoff_utc=at)
        return {"total": len(rows), "offset": offset, "items": rows[offset:offset+limit]}
    return Envelope(category=category, cutoff_utc=at, data=w.call(run))


@router.get("/journal/{trade_id}", response_model=Envelope)
def detail(request: Request, trade_id: str, category: Category, cutoff_utc: str):
    w, at = workspace(request), cutoff(cutoff_utc)
    def run():
        with w.store._mutex:
            t = w.trade(trade_id, category, at)
            return {"trade": t, "history": w.journal.history(trade_id, cutoff_utc=at),
                    "decision_snapshots": {k: w.journal.decision_snapshot(trade_id,k,cutoff_utc=at)
                        for k in t["decisions"]}}
    return Envelope(category=category, cutoff_utc=at, data=w.call(run))


@router.get("/analytics", response_model=Envelope)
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
            report = w.analytics.report(category=category,cutoff_utc=at,filters=filters,group_by="setup")
            series = w.analytics.longitudinal(category=category,cutoff_utc=at,period=period,filters=filters)
            report["row_count"] = len(report["rows"])
            report["rows"] = report["rows"][:100]
            return {"report": report, "series": series}
    return Envelope(category=category,cutoff_utc=at,data=w.call(run))


@router.get("/sessions", response_model=Envelope)
def sessions(request: Request, cutoff_utc: str,
             offset: int = Query(0, ge=0, le=100000), limit: int = Query(50, ge=1, le=100)):
    w, at = workspace(request), cutoff(cutoff_utc)
    def run():
        rows = w.store.sessions_at(at)
        return {"total": len(rows), "items": rows[offset:offset+limit]}
    return Envelope(cutoff_utc=at,data=w.call(run))


@router.get("/sessions/{session_id}", response_model=Envelope)
def session(request: Request, session_id: str, cutoff_utc: str, timeframe: Frame = "1m"):
    w, at = workspace(request), cutoff(cutoff_utc)
    def run():
        with w.store._mutex:
            s = next((s for s in w.store.sessions_at(at) if s["session_id"] == session_id),None)
            if s is None:
                raise HTTPException(404, "Session not visible at cutoff")
            bars = w.store.candles_at(session_id,at,timeframe=timeframe)
            snapshots = w.store.snapshots_at(session_id,at)
            return {"session":s,"candles":bars[-240:],"candle_count":len(bars),
                    "snapshot":w.store.latest_snapshot_at(session_id,at),
                    "timeline":[{"snapshot_id":x["snapshot_id"],"analysis_at_utc":x["analysis_at_utc"],
                                 "as_of_utc":x["as_of_utc"],"revision":x["revision"],
                                 "provenance":x["provenance"]} for x in snapshots[-100:]],
                    "gaps":w.store.gaps_at(session_id,at),
                    "label":"Historical inspection at selected knowledge cutoff; not independent practice"}
    return Envelope(cutoff_utc=at,data=w.call(run))


@router.get("/coach/trade/{trade_id}", response_model=Envelope)
def coach_trade(request: Request, trade_id: str, category: Category, cutoff_utc: str):
    w, at = workspace(request), cutoff(cutoff_utc)
    return Envelope(category=category,cutoff_utc=at,data=w.call(
        lambda:w.coach.trade_review(trade_id,category=category,cutoff_utc=at)))


@router.get("/coach/period", response_model=Envelope)
def coach_period(request: Request, category: Category, cutoff_utc: str,
                 period: Literal["day","week","month"], key: str = Query(...,max_length=10)):
    w, at = workspace(request), cutoff(cutoff_utc)
    return Envelope(category=category,cutoff_utc=at,data=w.call(
        lambda:w.coach.period_review(category=category,cutoff_utc=at,period=period,key=key)))


@router.post("/guided", response_model=Envelope)
def guided(request: Request, command: GuidedCommand):
    # Reject cross-origin browser requests; no CORS or credentialed remote access.
    origin = request.headers.get("origin")
    if origin and origin != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "Same-origin request required")
    w = workspace(request)
    return Envelope(data=w.call(lambda:w.guided(command)))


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
            return {"trade_id":trade_id,"record_id":result}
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


def install_workspace(app):
    app.include_router(router)

    @app.middleware("http")
    async def no_store(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/workspace"):
            response.headers["Cache-Control"] = "no-store"
        return response
