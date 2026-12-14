"""Local historical workspace adapter. No brokerage or independent practice routes."""
from datetime import date
from threading import Lock, BoundedSemaphore
import sqlite3
from typing import Literal, Optional
from pathlib import Path
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field
from src.session_storage import SessionStorage, RecordingError, stamp, now
from src.trading_journal import TradingJournal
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
    def __init__(self, directory, *, demo=False):
        self.store = SessionStorage(directory)
        self.demo = demo
        self.slots = BoundedSemaphore(2)
        self.replay_lock = Lock()
        self.replay = None
        try:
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
        "journal_write": False, "guided_replay": w is not None,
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


def install_workspace(app):
    app.include_router(router)

    @app.middleware("http")
    async def no_store(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/workspace"):
            response.headers["Cache-Control"] = "no-store"
        return response
