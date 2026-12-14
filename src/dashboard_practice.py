"""Separate, synthetic-only practice application; no general historical API.

The database is permanently dedicated to this application. This boundary protects
HTTP clients, not people with direct filesystem access or knowledge of a fixture.
"""
from contextlib import asynccontextmanager
from pathlib import Path
from threading import RLock
from typing import Literal, Optional
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictStr, conint
from starlette.middleware.trustedhost import TrustedHostMiddleware
from src.session_storage import SessionStorage, now, decode, RecordingError
from src.market_replay import MarketReplay
from src.blind_practice import BlindPractice
from src.trading_coach import TradingCoach
from src.trading_journal import TradingJournal
from src.dashboard_projections import ReplayProjection

Qty = conint(strict=True, ge=1, le=1000)
Frame = Literal["1m","5m","15m","30m","1h","4h"]


class Command(BaseModel):
    action: Literal["start","resume","view","play","pause","step","event","advance",
                    "seek","reset","timeframe","speed","guided","blind","reveal",
                    "plan","submit","cancel","stop","note","finish","review","save_review","history","hindsight","review_history","load_review"]
    attempt_id: Optional[str] = Field(default=None,max_length=100)
    session_id: Optional[str] = Field(default=None,max_length=200)
    commission_per_contract: Optional[StrictStr] = Field(default=None,max_length=40)
    fee_per_contract: Optional[StrictStr] = Field(default=None,max_length=40)
    slippage_ticks: conint(strict=True,ge=0,le=100) = 1
    max_fill_per_bar: Qty = 100
    cursor_utc: Optional[str] = Field(default=None,max_length=64)
    through_sequence: Optional[int] = Field(default=None,ge=0)
    timeframe: Optional[Frame] = None
    seconds: Optional[float] = Field(default=None,ge=0,le=2)
    speed: Optional[float] = Field(default=None,gt=0,le=100)
    direction: Optional[Literal["long","short"]] = None
    entry: Optional[StrictStr] = Field(default=None,max_length=40)
    stop: Optional[StrictStr] = Field(default=None,max_length=40)
    quantity: Optional[Qty] = None
    targets: list[tuple[StrictStr,Qty]] = Field(default_factory=list,max_length=4)
    kind: Literal["market","limit"] = "market"
    limit: Optional[StrictStr] = Field(default=None,max_length=40)
    exit: bool = False
    reasoning: str = Field(default="",max_length=8000)
    observations: list[str] = Field(default_factory=list,max_length=20)
    order_id: Optional[str] = Field(default=None,max_length=200)
    confirm: bool = False
    parent_id: Optional[str] = Field(default=None,max_length=200)
    review_id: Optional[str] = Field(default=None,max_length=200)

    class Config:
        extra="forbid"


class Response(BaseModel):
    attempt_id: Optional[str] = None
    exposure: Optional[Literal["independent","assisted","repeated","review"]] = None
    view: Optional[ReplayProjection] = None
    review: Optional[dict] = None
    history: Optional[list[dict]] = None
    hindsight: Optional[dict] = None
    review_history: Optional[list[dict]] = None
    assumptions: Optional[dict] = None


class IsolatedPractice:
    def __init__(self,directory):
        self.store=SessionStorage(directory)
        self.lock=RLock()
        self.attempt=None
        try:
            marked=self.store._one("SELECT name FROM sqlite_master WHERE type='table' AND name='isolated_practice_v1'")
            if not marked:
                if self.store.sessions_at(now()) or self.store._one("SELECT name FROM sqlite_master WHERE name IN ('journal_trades','replay_checkpoints_v1','coach_reviews')"):
                    raise ValueError("Use a new dedicated synthetic practice directory")
                with self.store._transaction():
                    self.store._db.execute("CREATE TABLE isolated_practice_v1 (id INTEGER PRIMARY KEY CHECK(id=1), active TEXT)")
                    self.store._db.execute("INSERT INTO isolated_practice_v1 VALUES(1,NULL)")
            if not self.store.sessions_at(now()):
                from examples.live_first_market_replay import populate
                populate(self.store)
            sessions=self.store.sessions_at(now())
            if any(s["instrument"]["data_source"]!="synthetic" for s in sessions):
                raise ValueError("Synthetic practice only")
            self.coach=TradingCoach(TradingJournal(self.store))
            active=self.store._one("SELECT active FROM isolated_practice_v1 WHERE id=1")[0]
            if active:
                self.attempt=BlindPractice(self.store,attempt_id=active)
        except BaseException:
            self.store.close()
            raise

    def close(self):
        self.store.close()

    def index(self):
        # No cursor endpoints, outcome, end time, snapshots or journal IDs.
        return [{"session_id":s["session_id"],"contract":s["instrument"]["contract_name"],
                 "trading_date":s["trading_date"]} for s in MarketReplay.sessions(self.store)]

    def history(self):
        if not self.store._one("SELECT name FROM sqlite_master WHERE name='replay_checkpoints_v1'"):
            return []
        rows=self.store._db.execute("SELECT c.* FROM replay_checkpoints_v1 c JOIN "
            "(SELECT max(n) n FROM replay_checkpoints_v1 GROUP BY attempt) x ON c.n=x.n ORDER BY c.n DESC LIMIT 100").fetchall()
        # Metadata only, no outcome/cursor or unseen future information.
        return [{"attempt_id":s["attempt"],"session_id":s["session"],"mode":s["mode"],
                 "repeated":s["repeat_recording"],"assisted":s["assisted"],"hindsight":s["hindsight"]}
                for s in map(decode,rows)]

    def activate(self,p):
        with self.store._transaction():
            self.store._db.execute("UPDATE isolated_practice_v1 SET active=? WHERE id=1",(p.attempt_id,))
        self.attempt=p

    def project(self,review=None):
        p=self.attempt
        if p is None:
            return Response()
        v=p.view()
        v["candles"]=v["candles"][-240:]
        state=p._state
        exposure=("review" if state["hindsight"] or state["mode"]=="review" else
                  "repeated" if state["repeat_recording"] else "assisted" if state["assisted"] else "independent")
        # Only engine projection; no direct checkpoint or journal response.
        return Response(attempt_id=p.attempt_id,exposure=exposure,view=v,review=review,
            assumptions={"slippage_ticks":state["slippage_ticks"],"max_fill_per_bar":state["cap"],
                         "commission_per_contract":state["commission"],"fee_per_contract":state["fee"]})

    def command(self,c):
        with self.lock:
            a=c.action
            if a=="history":
                return Response(history=self.history())
            p=self.attempt
            if a=="start":
                if p is not None and not p._state["hindsight"]:
                    raise ValueError("Finish current attempt before starting another")
                if not c.confirm or not c.session_id:
                    raise ValueError("Confirm new attempt and select recording")
                # Start at recorded opening only, not an arbitrary future cursor.
                self.activate(BlindPractice(self.store,c.session_id,commission_per_contract=c.commission_per_contract,
                    fee_per_contract=c.fee_per_contract,slippage_ticks=c.slippage_ticks,max_fill_per_bar=c.max_fill_per_bar))
                return self.project()
            if a=="resume":
                if p is not None and p.attempt_id!=c.attempt_id and not p._state["hindsight"]:
                    raise ValueError("Finish current attempt before switching")
                if not c.attempt_id:
                    raise ValueError("Attempt required")
                candidate=BlindPractice(self.store,attempt_id=c.attempt_id)
                # Once another attempt has run on this recording, old attempts
                # must never resume editable (future exposure across attempts).
                if p is None or candidate.attempt_id!=p.attempt_id:
                    if not candidate._state["hindsight"]:
                        candidate.set_mode("review")
                        candidate.review(reveal_future=True)
                self.activate(candidate)
                return self.project()
            if p is None:
                if a=="view": return Response()
                raise ValueError("Start practice first")
            if a=="view": return self.project()
            if c.attempt_id!=p.attempt_id:
                raise ValueError("Active attempt identity required")
            if a=="play": p.play()
            elif a=="pause": p.pause()
            elif a=="step": p.step_candle()
            elif a=="event": p.step_event()
            elif a=="advance":
                if c.seconds is None: raise ValueError("Elapsed time required")
                p.advance(c.seconds)
            elif a=="seek":
                if c.cursor_utc is None: raise ValueError("Cursor required")
                # Forward seek is not a practice decision: require explicit
                # finish before inspecting unseen future via arbitrary seek.
                from src.session_storage import stamp
                target=stamp(c.cursor_utc)
                high=p._state["highwater"]
                if not p._state["hindsight"] and (target>high[0] or
                    (target==high[0] and (c.through_sequence is None or c.through_sequence>high[1]))):
                    raise ValueError("Cannot seek beyond practice frontier")
                p.seek(target,through_sequence=c.through_sequence)
            elif a=="reset": p.reset()
            elif a=="timeframe": p.set_timeframe(c.timeframe)
            elif a=="speed": p.set_speed(c.speed)
            elif a in ("guided","blind"):
                if p._state["hindsight"]: raise ValueError("Finished attempt is review only")
                if a=="guided" and not c.confirm: raise ValueError("Confirm assisted exposure")
                p.set_mode(a)
            elif a=="reveal":
                if not c.confirm: raise ValueError("Confirm assisted exposure")
                p.reveal_analysis()
            elif a=="plan":
                if not c.confirm: raise ValueError("Confirm simulated plan")
                p.create_trade(direction=c.direction,entry=c.entry,stop=c.stop,size=c.quantity,
                               targets=c.targets,reasoning=c.reasoning)
            elif a=="submit":
                if not c.confirm: raise ValueError("Confirm simulated order")
                p.submit(size=c.quantity,kind=c.kind,limit=c.limit,exit=c.exit,reasoning=c.reasoning)
            elif a=="cancel": p.cancel(c.order_id)
            elif a=="stop": p.adjust_stop(c.stop,reasoning=c.reasoning)
            elif a=="note": p.note(c.reasoning,observations=c.observations)
            elif a=="finish":
                if not c.confirm: raise ValueError("Confirm irreversible hindsight exposure")
                p.pause()
                p.set_mode("review")
                p.review(reveal_future=True,reveal_actual=False)
            elif a in ("hindsight","review_history","load_review"):
                if not c.confirm or not p._state["hindsight"] or p.view()["mode"]!="review":
                    raise ValueError("Finish attempt before accessing hindsight")
                response=self.project()
                if a=="hindsight":
                    revealed=p.review(reveal_future=True,reveal_actual=False)["hindsight"]
                    revealed["candles"]=revealed["candles"][-240:]
                    revealed["snapshots"]=revealed["snapshots"][-100:]
                    response.hindsight=revealed
                elif a=="review_history":
                    response.review_history=[{k:v for k,v in x.items() if k!="body"} for x in self.coach.history(category="replay",scope="practice",subject=p.attempt_id)[-100:]]
                else:
                    review=self.coach.get_review(c.review_id,category="replay")
                    if review["scope"]!="practice" or review["subject"]!=p.attempt_id: raise ValueError("Review belongs to a different attempt")
                    response.review=review
                return response
            elif a in ("review","save_review"):
                if not c.confirm or not p._state["hindsight"] or p.view()["mode"]!="review":
                    raise ValueError("Finish attempt before explicit coaching review")
                report=(self.coach.replay_attempt_review(p,reveal_future=True) if a=="review" else
                        self.coach.save_replay_attempt_review(p,reveal_future=True,parent_id=c.parent_id))
                return self.project(report)
            return self.project()


def create_practice_app(directory):
    @asynccontextmanager
    async def lifespan(app):
        app.state.practice=IsolatedPractice(directory)
        try: yield
        finally: app.state.practice.close()
    app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=["localhost","127.0.0.1","testserver"])

    @app.middleware("http")
    async def boundary(request,call_next):
        path=request.url.path
        if path not in ("/","/api/practice/sessions","/api/practice/command") and not path.startswith("/assets/"):
            return JSONResponse({"detail":"Unavailable in isolated practice"},status_code=404,
                                headers={"Cache-Control":"no-store"})
        origin=request.headers.get("origin")
        if origin and origin!=str(request.base_url).rstrip("/"):
            return JSONResponse({"detail":"Same-origin only"},status_code=403)
        if request.method=="POST":
            try: length=int(request.headers.get("content-length","-1"))
            except ValueError: length=-1
            if length<0 or length>64000:
                return JSONResponse({"detail":"Bounded JSON command required"},status_code=413,headers={"Cache-Control":"no-store"})
        response=await call_next(request)
        response.headers["Cache-Control"]="no-store"
        return response

    @app.get("/api/practice/sessions")
    def sessions(request:Request):
        p=request.app.state.practice
        with p.lock: return {"items":p.index()}

    @app.post("/api/practice/command",response_model=Response)
    def command(request:Request,body:Command):
        try: return request.app.state.practice.command(body)
        except RecordingError: raise HTTPException(503,"Practice storage unavailable")
        except (ValueError,TypeError,KeyError,AttributeError): raise HTTPException(422,"Practice command rejected")

    dist=Path(__file__).resolve().parents[1]/"dashboard"/"dist"
    if (dist/"assets").is_dir(): app.mount("/assets",StaticFiles(directory=dist/"assets"),name="assets")
    @app.get("/")
    def root(practice:int=0):
        if not practice: return RedirectResponse('/?practice=1')
        if not (dist/"index.html").exists(): return JSONResponse({"error":"Build dashboard first"},status_code=503)
        return FileResponse(dist/"index.html")
    return app
