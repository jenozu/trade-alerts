"""Loopback-only local runtime. Start via python -m src.live_first_app."""
from contextlib import asynccontextmanager
from datetime import datetime,timezone,timedelta
from pathlib import Path
from threading import Thread,Event
import argparse,json,os

from fastapi import FastAPI
from fastapi.responses import FileResponse,RedirectResponse,JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from src.live_first_runtime import Orchestrator,Publication,stamp
from src.live_first_sources import Synthetic,Mock

def create_app(mode="synthetic", *, subscription=None, gaps=(), interval=1):
    if mode not in ("synthetic","mock","live"): raise ValueError("unknown mode")
    if mode=="live" and subscription not in ("sim","live"): raise ValueError("explicit subscription required")
    normalized=[]
    for pair in gaps:
        if not isinstance(pair,(list,tuple)) or len(pair)!=2: raise ValueError("closure pair required")
        lo,hi=map(stamp,pair)
        if lo>=hi or lo.second or hi.second or lo.microsecond or hi.microsecond: raise ValueError("invalid closure interval")
        normalized.append((lo.isoformat(),hi.isoformat()))
    gaps=tuple(normalized)
    publication=Publication(); stop=Event()
    def worker():
        source=runtime=None
        try:
            if mode=="synthetic": source=Synthetic()
            elif mode=="mock": source=Mock()
            else:
                from src.live_projectx import local_manager
                source=local_manager(live=subscription=="live")
                source.known_closed_gaps=tuple(gaps)
            runtime=Orchestrator(mode,approved_gaps=source.gaps if mode!="live" else gaps,publication=publication)
            while not stop.is_set():
                source.step()
                manager=getattr(source,"manager",source)
                store=getattr(manager,"store",None)
                if store is not None and (store.mismatches or store.correction):
                    runtime.block("provider_integrity_failure_restart_required")
                else:
                    view=source.view()
                    if mode=='live' and view and store:
                        clocks=(store.last_event,store.last_trade,store.last_trade_time)
                        view['provider_expires_utc']=(min(clocks)+timedelta(seconds=manager.receipt_age)).isoformat() if all(clocks) else None
                    runtime.consume(view)
                stop.wait(interval)
        except Exception as exc:
            publication.set(dict(mode=mode,status="runtime_failed:"+type(exc).__name__,bundle=None))
        finally:
            if source: source.close()
            if stop.is_set(): publication.set(dict(mode=mode,status="stopped",bundle=None))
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
        return {"mode":mode,"status":v["status"],"read_only":True,"persistent_recording":False}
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
    p.add_argument("--port",type=int,default=8765); a=p.parse_args()
    gaps=json.loads(Path(a.approved_gaps).read_text()) if a.approved_gaps else []
    if a.mode=="live" and not a.approved_gaps: p.error("live requires explicitly reviewed closure intervals JSON")
    import uvicorn
    uvicorn.run(create_app(a.mode,subscription=a.subscription,gaps=gaps),host="127.0.0.1",port=a.port,access_log=False)
if __name__=="__main__": main()
