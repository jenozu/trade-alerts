"""Loopback-only local runtime. Start via python -m src.live_first_app."""
from contextlib import asynccontextmanager
from datetime import datetime,timezone,timedelta
from pathlib import Path
from threading import Thread,Event,Lock
import argparse,json,os

from fastapi import FastAPI,Request
from fastapi.responses import FileResponse,RedirectResponse,JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from src.live_first_runtime import Orchestrator,Publication,stamp
from src.live_first_sources import Synthetic,Mock
from src.premarket_refresh_service import PremarketRefresh

# ~90 calendar days ≈ 370 4h session bars before the observation start; the
# newest 500 bars per timeframe are kept, so the initial ATR weight is negligible.
SNR_SEED_DAYS = 90

def load_rollover_start(path):
    """Reviewed rollover-based startup record (docs/LIVE_ROLLOVER_STARTUP.md)."""
    cfg=json.loads(Path(path).read_text(encoding="utf-8"))
    required={"contract_id","history_start_utc","feed_minimum_bars"}
    if not isinstance(cfg,dict) or required-cfg.keys(): raise ValueError("rollover start record incomplete")
    if type(cfg["feed_minimum_bars"]) is not int or cfg["feed_minimum_bars"]<=0: raise ValueError("invalid feed_minimum_bars")
    return cfg

def create_app(mode="synthetic", *, refresh_clock=None, refresh_timeout=30.0, subscription=None, gaps=(), interval=1, workspace_directory=None, workspace_demo=False, record_synthetic=False, rollover_start=None, seed_closures=()):
    if record_synthetic and (mode!='synthetic' or not workspace_directory): raise ValueError('recording requires explicit synthetic mode and workspace directory')
    if workspace_demo and (mode!="synthetic" or not workspace_directory): raise ValueError("demo requires synthetic mode and explicit workspace directory")
    if mode not in ("synthetic","mock","live"): raise ValueError("unknown mode")
    if rollover_start is not None and mode!="live": raise ValueError("rollover start applies to live mode only")
    if seed_closures and rollover_start is None: raise ValueError("seed closures apply to rollover startup only")
    if mode=="live" and subscription not in ("sim","live"): raise ValueError("explicit subscription required")
    normalized=[]
    for pair in gaps:
        if not isinstance(pair,(list,tuple)) or len(pair)!=2: raise ValueError("closure pair required")
        lo,hi=map(stamp,pair)
        if lo>=hi or lo.second or hi.second or lo.microsecond or hi.microsecond: raise ValueError("invalid closure interval")
        normalized.append((lo.isoformat(),hi.isoformat()))
    gaps=tuple(normalized)
    def live_current(value):
        """Live bundles stay visible only within the provider receipt deadline
        and completed-bar age bound (shared by /api/state and B01 refresh)."""
        bundle=value.get("bundle")
        if mode!="live" or not bundle: return True
        s=bundle["snapshot"]; c=s["last_completed_candle"]
        deadline=value.get("provider_expires_utc")
        return not (deadline is None or datetime.now(timezone.utc)>=datetime.fromisoformat(deadline) or c is None or (datetime.now(timezone.utc)-datetime.fromisoformat(c["close_utc"])).total_seconds()>s["feed"]["max_completed_age_seconds"])
    def visible(value):
        return value if live_current(value) else dict(mode=mode,status="completed_bar_expired",bundle=None)
    publication=Publication(); refresh=PremarketRefresh(clock=refresh_clock,timeout_seconds=refresh_timeout,is_current=live_current,expected_origin="engine_recorded" if mode=="live" else "engine_reconstructed"); stop=Event(); feed_lock=Lock(); feed_error=[]; live_source={}
    def pump(source):
        try:
            while not stop.is_set():
                with feed_lock:
                    source.step()
                    idle=getattr(source,"hub",None) is None
                # Connected: the hub read itself waits for data. Disconnected or
                # backing off: do not spin.
                stop.wait(0.2 if idle else 0.001)
        except Exception:
            feed_error.append(True)
    def worker():
        source=runtime=None; failed=False
        try:
            if mode=="synthetic": source=Synthetic()
            elif mode=="mock": source=Mock()
            else:
                from src.live_projectx import local_manager
                # Rollover startup seeds signed SNR ATR from the same contract's
                # verified history before the observation start (in memory only).
                settings={} if rollover_start is None else dict(
                    rollover_start=rollover_start,minimum_bars=rollover_start["feed_minimum_bars"],
                    snr_seed_days=SNR_SEED_DAYS,snr_seed_closures=tuple(seed_closures))
                source=local_manager(live=subscription=="live",**settings)
                source.known_closed_gaps=tuple(gaps)
                live_source["manager"]=source
            recorder=None
            if record_synthetic and app.state.workspace is not None:
                from src.dashboard_workspace import SyntheticRecorder
                recorder=SyntheticRecorder(app.state.workspace)
            # B02: the full strategy runs on a worker; independent SNR/context is
            # published first. Refresh completion is evaluated on every publication.
            runtime=Orchestrator(mode,approved_gaps=source.gaps if mode!="live" else gaps,publication=publication,recorder=recorder,
                background_strategy=True,partial_requested=refresh.has_pending,on_publish=refresh.tick)
            live_source["runtime"]=runtime
            if mode=="live":
                # The live hub delivers ~10 events/s and step() handles one event,
                # so a once-per-second step() fell further behind every second and
                # every trade became "late" (observed 2026-12-14). A dedicated feed
                # thread drains the stream continuously; analysis takes detached
                # views under the same lock and runs outside it.
                feed_thread=Thread(target=pump,args=(source,),daemon=True,name="mnq-feed"); feed_thread.start()
            while not stop.is_set():
                # A simulated clock only advances while the strategy worker is idle
                # (bars arrive slower than analysis, as in live trading) or when a
                # manual refresh asks for new evidence (at most once per strategy run).
                if mode!="live" and (not runtime.strategy_busy() or (refresh.has_pending() and runtime.refresh_may_preempt())): source.step()
                if feed_error: raise RuntimeError("feed_thread_failed")
                with feed_lock:
                    manager=getattr(source,"manager",source)
                    store=getattr(manager,"store",None)
                    integrity_failed=store is not None and (store.mismatches or store.correction)
                    view=None if integrity_failed else source.view()
                    if mode=='live' and view and store:
                        clocks=(store.last_event,store.last_trade,store.last_trade_time)
                        view['provider_expires_utc']=(min(clocks)+timedelta(seconds=manager.receipt_age)).isoformat() if all(clocks) else None
                if integrity_failed:
                    runtime.block("provider_integrity_failure_restart_required")
                else:
                    runtime.consume(view)
                if recorder is not None: recorder.observe(publication.get())
                refresh.tick(publication.get())
                stop.wait(interval)
        except Exception as exc:
            failed=True
            publication.set(dict(mode=mode,status="runtime_failed:"+type(exc).__name__,bundle=None))
        finally:
            stopping=stop.is_set()
            if runtime: runtime.close_worker()
            if source:
                stop.set()  # also ends the live feed thread
                with feed_lock: source.close()
            if stopping and not failed: publication.set(dict(mode=mode,status="stopped",bundle=None))
            if runtime and runtime.recorder: runtime.recorder.close()
            if stop.is_set() and record_synthetic and app.state.workspace is not None:
                app.state.workspace.close()
    @asynccontextmanager
    async def lifespan(app):
        app.state.workspace=None
        if workspace_directory is not None:
            try:
                from src.dashboard_workspace import Workspace
                def current_instrument():
                    if mode!="live": return None
                    value=publication.get()
                    bundle=value.get("bundle")
                    return bundle["snapshot"]["instrument"] if bundle else None
                app.state.workspace=Workspace(workspace_directory,demo=workspace_demo,instrument_source=current_instrument)
            except Exception:
                # Storage failure must not stop the read-only live runtime.
                app.state.workspace=None
        stop.clear(); thread=Thread(target=worker,daemon=True,name="mnq-runtime"); thread.start()
        try: yield
        finally:
            stop.set(); thread.join(timeout=10)
            publication.set(dict(mode=mode,status="stopped",bundle=None))
            if app.state.workspace is not None and (not thread.is_alive() or not record_synthetic):
                app.state.workspace.close()
                app.state.workspace=None
    app=FastAPI(lifespan=lifespan)
    from src.dashboard_workspace import install_workspace
    install_workspace(app)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=["127.0.0.1","localhost","testserver"])
    @app.get("/api/state")
    def state():
        value=publication.get()
        value.setdefault("mode",mode)
        value=visible(value)
        return JSONResponse(value,headers={"Cache-Control":"no-store"})
    @app.post("/api/premarket/refresh")
    async def premarket_refresh(request: Request):
        # Simple cross-site form posts cannot set a JSON content type.
        if request.headers.get("content-type","").split(";")[0].strip()!="application/json":
            return JSONResponse({"error":"application/json required"},status_code=415)
        record,created=refresh.request(visible(publication.get()))
        return JSONResponse(record,status_code=202 if created else 200,headers={"Cache-Control":"no-store"})
    @app.get("/api/premarket/refresh/{request_id}")
    def premarket_refresh_status(request_id: str):
        record=refresh.get(request_id,visible(publication.get()))
        if record is None: return JSONResponse({"error":"unknown request"},status_code=404)
        return JSONResponse(record,headers={"Cache-Control":"no-store"})
    @app.get("/api/premarket")
    def premarket_summary():
        return JSONResponse(refresh.summary(visible(publication.get())),headers={"Cache-Control":"no-store"})
    @app.get("/api/health")
    def health():
        v=publication.get()
        w=getattr(app.state,"workspace",None)
        out={"mode":mode,"status":v["status"],"read_only":True,"persistent_recording":bool(w and w.recording_status=="enabled"),"recording_status":w.recording_status if w else ("unavailable" if record_synthetic else "disabled")}
        runtime=live_source.get("runtime")
        if runtime is not None:
            # B02 stage outcome counts only (no prices, snapshots or errors).
            out["runtime_stats"]=dict(runtime.stats,epoch=runtime.epoch,last_rejection=runtime.last_error.split(":")[0][:80] if runtime.last_error and mode!="live" else None)
        manager=live_source.get("manager")
        if manager is not None:
            # Counts and states only: no prices, payloads, tokens or provider errors.
            with feed_lock: out["feed_diagnostics"]=manager.diagnostics()
        return out
    dist=Path(__file__).resolve().parents[1]/"dashboard"/"dist"
    if (dist/"assets").is_dir(): app.mount("/assets",StaticFiles(directory=dist/"assets"),name="assets")
    @app.get("/")
    def root(runtime: int=0):
        if not runtime: return RedirectResponse("/?runtime=1")
        if not (dist/"index.html").exists(): return JSONResponse({"error":"Build dashboard first (npm run build)"},status_code=503)
        return FileResponse(dist/"index.html",headers={"Cache-Control":"no-store"})
    return app

def main():
    p=argparse.ArgumentParser(); p.add_argument("--mode",choices=["synthetic","mock","live"],default="synthetic")
    p.add_argument("--subscription",choices=["sim","live"]); p.add_argument("--approved-gaps")
    p.add_argument("--rollover-start",help="reviewed rollover startup JSON (live only)")
    p.add_argument("--seed-closures",help="unverified holiday candidate intervals JSON (diagnostic only; never grants closure permissions)")
    p.add_argument("--workspace-directory"); p.add_argument("--workspace-demo",action="store_true")
    p.add_argument("--practice-only",action="store_true"); p.add_argument("--record-synthetic",action="store_true")
    p.add_argument("--port",type=int,default=8765); a=p.parse_args()
    if a.practice_only:
        if a.mode!="synthetic" or not a.workspace_directory or a.workspace_demo or a.subscription or a.approved_gaps or a.record_synthetic or a.rollover_start or a.seed_closures:
            p.error("isolated practice requires synthetic mode and a dedicated workspace directory")
        from src.dashboard_practice import create_practice_app
        import uvicorn
        uvicorn.run(create_practice_app(a.workspace_directory),host="127.0.0.1",port=a.port,access_log=False)
        return
    rollover=load_rollover_start(a.rollover_start) if a.rollover_start else None
    if rollover and a.mode!="live": p.error("--rollover-start applies to live mode only")
    if a.seed_closures and not rollover: p.error("--seed-closures requires --rollover-start")
    seed_closures=json.loads(Path(a.seed_closures).read_text()) if a.seed_closures else []
    gaps=json.loads(Path(a.approved_gaps).read_text()) if a.approved_gaps else []
    if a.mode=="live" and not a.approved_gaps: p.error("live requires explicitly reviewed closure intervals JSON")
    import uvicorn
    uvicorn.run(create_app(a.mode,subscription=a.subscription,gaps=gaps,workspace_directory=a.workspace_directory,workspace_demo=a.workspace_demo,record_synthetic=a.record_synthetic,rollover_start=rollover,seed_closures=seed_closures),host="127.0.0.1",port=a.port,access_log=False)
if __name__=="__main__": main()
