"""Loopback-only local runtime. Start via python -m src.live_first_app."""
from contextlib import asynccontextmanager
from datetime import datetime,timezone,timedelta
from pathlib import Path
from threading import Thread,Event,Lock
import argparse,json,os

from fastapi import FastAPI
from fastapi.responses import FileResponse,RedirectResponse,JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from src.live_first_runtime import Orchestrator,Publication,stamp
from src.live_first_sources import Synthetic,Mock

def load_rollover_start(path):
    """Reviewed rollover-based startup record (docs/LIVE_ROLLOVER_STARTUP.md)."""
    cfg=json.loads(Path(path).read_text(encoding="utf-8"))
    required={"contract_id","history_start_utc","feed_minimum_bars"}
    if not isinstance(cfg,dict) or required-cfg.keys(): raise ValueError("rollover start record incomplete")
    if type(cfg["feed_minimum_bars"]) is not int or cfg["feed_minimum_bars"]<=0: raise ValueError("invalid feed_minimum_bars")
    return cfg

def create_app(mode="synthetic", *, subscription=None, gaps=(), interval=1, rollover_start=None):
    if mode not in ("synthetic","mock","live"): raise ValueError("unknown mode")
    if rollover_start is not None and mode!="live": raise ValueError("rollover start applies to live mode only")
    if mode=="live" and subscription not in ("sim","live"): raise ValueError("explicit subscription required")
    normalized=[]
    for pair in gaps:
        if not isinstance(pair,(list,tuple)) or len(pair)!=2: raise ValueError("closure pair required")
        lo,hi=map(stamp,pair)
        if lo>=hi or lo.second or hi.second or lo.microsecond or hi.microsecond: raise ValueError("invalid closure interval")
        normalized.append((lo.isoformat(),hi.isoformat()))
    gaps=tuple(normalized)
    publication=Publication(); stop=Event(); feed_lock=Lock(); feed_error=[]; live_source={}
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
                settings={} if rollover_start is None else dict(
                    rollover_start=rollover_start,minimum_bars=rollover_start["feed_minimum_bars"])
                source=local_manager(live=subscription=="live",**settings)
                source.known_closed_gaps=tuple(gaps)
                live_source["manager"]=source
            runtime=Orchestrator(mode,approved_gaps=source.gaps if mode!="live" else gaps,publication=publication)
            if mode=="live":
                # The live hub delivers ~10 events/s and step() handles one event,
                # so a once-per-second step() fell further behind every second and
                # every trade became "late" (observed 2026-12-14). A dedicated feed
                # thread drains the stream continuously; analysis takes detached
                # views under the same lock and runs outside it.
                feed_thread=Thread(target=pump,args=(source,),daemon=True,name="mnq-feed"); feed_thread.start()
            while not stop.is_set():
                if mode!="live": source.step()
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
                stop.wait(interval)
        except Exception as exc:
            failed=True
            publication.set(dict(mode=mode,status="runtime_failed:"+type(exc).__name__,bundle=None))
        finally:
            stopping=stop.is_set()
            if source:
                stop.set()  # also ends the live feed thread
                with feed_lock: source.close()
            if stopping and not failed: publication.set(dict(mode=mode,status="stopped",bundle=None))
            if runtime and runtime.recorder: runtime.recorder.close()
    @asynccontextmanager
    async def lifespan(app):
        stop.clear(); thread=Thread(target=worker,daemon=True,name="mnq-runtime"); thread.start()
        try: yield
        finally:
            stop.set(); thread.join(timeout=10)
            publication.set(dict(mode=mode,status="stopped",bundle=None))
    app=FastAPI(lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=["127.0.0.1","localhost","testserver"])
    @app.get("/api/state")
    def state():
        value=publication.get()
        value.setdefault("mode",mode)
        bundle=value.get("bundle")
        if mode=="live" and bundle:
            s=bundle["snapshot"]; c=s["last_completed_candle"]
            deadline=value.get("provider_expires_utc")
            if deadline is None or datetime.now(timezone.utc)>=datetime.fromisoformat(deadline) or c is None or (datetime.now(timezone.utc)-datetime.fromisoformat(c["close_utc"])).total_seconds()>s["feed"]["max_completed_age_seconds"]:
                value=dict(mode=mode,status="completed_bar_expired",bundle=None)
        return JSONResponse(value,headers={"Cache-Control":"no-store"})
    @app.get("/api/health")
    def health():
        v=publication.get()
        out={"mode":mode,"status":v["status"],"read_only":True,"persistent_recording":False}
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
    p.add_argument("--port",type=int,default=8765); a=p.parse_args()
    rollover=load_rollover_start(a.rollover_start) if a.rollover_start else None
    if rollover and a.mode!="live": p.error("--rollover-start applies to live mode only")
    gaps=json.loads(Path(a.approved_gaps).read_text()) if a.approved_gaps else []
    if a.mode=="live" and not a.approved_gaps: p.error("live requires explicitly reviewed closure intervals JSON")
    import uvicorn
    uvicorn.run(create_app(a.mode,subscription=a.subscription,gaps=gaps,rollover_start=rollover),host="127.0.0.1",port=a.port,access_log=False)
if __name__=="__main__": main()
