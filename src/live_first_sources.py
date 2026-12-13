"""Deterministic offline market observations and a mocked ProjectX transport.
No manually-authored analysis snapshots and no real network calls.
"""
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from src.live_projectx import ConnectionManager, FeedError
UTC=timezone.utc
ET=ZoneInfo("America/New_York")
M=timedelta(minutes=1)
START=datetime(2026,12,1,18,tzinfo=ET).astimezone(UTC)
FIRST=datetime(2026,12,10,9,24,tzinfo=ET).astimezone(UTC)
CID="CON.F.US.MNQ.Z26"

def market_open(t):
    x=t.astimezone(ET)
    return (x.weekday()<5 and x.hour!=17 and not(x.weekday()==4 and x.hour>=17)) or (x.weekday()==6 and x.hour>=18)

def history():
    t=START; p=80000; rows=[]; gaps=[]; prev=None
    while t<FIRST+timedelta(minutes=40):
        if market_open(t):
            if prev is not None and t>prev: gaps.append((prev.isoformat(),t.isoformat()))
            q=p+1+(len(rows)%7-3)
            rows.append(dict(t=t.isoformat(),o=p/4,h=(max(p,q)+4)/4,l=(min(p,q)-4)/4,c=q/4,v=100+len(rows)%19))
            p=q; prev=t+M
        t+=M
    return rows,gaps

def inst():
    return dict(symbol="MNQ",contract_id="SYNTH:MNQ:2026-12",contract_name="MNQZ26",
        tick_size=.25,tick_value=.5,point_multiplier=2,currency="USD",
        rollover_id="synthetic-2026-12",data_source="synthetic",metadata_verified=False)

class Synthetic:
    def __init__(self):
        self.rows,self.gaps=history(); self.now=FIRST; self.index=0; self.completed=[]
    def step(self):
        self.now+=timedelta(seconds=30)
        while self.index<len(self.rows):
            r=self.rows[self.index]; t=datetime.fromisoformat(r["t"])
            if t+M>self.now: break
            self.completed.append(self.convert(r,True,t+M)); self.index+=1
    def convert(self,r,done,received):
        t=datetime.fromisoformat(r["t"])
        return dict(instrument=inst(),timeframe="1m",open_utc=t.isoformat(),
            close_utc=(t+M).isoformat(),available_at_utc=received.isoformat(),
            received_at_utc=received.isoformat(),completed=done,open=r["o"],high=r["h"],
            low=r["l"],close=r["c"],volume=r["v"] if done else None)
    def view(self):
        # Preview contains only a synthetic opening print, never the future OHLC.
        p=None
        if self.index<len(self.rows):
            r=self.rows[self.index]; t=datetime.fromisoformat(r["t"])
            if t<=self.now<t+M:
                r=dict(r,h=r["o"],l=r["o"],c=r["o"])
                p=self.convert(r,False,self.now)
        age=(self.now-datetime.fromisoformat(self.completed[-1]["close_utc"])).total_seconds() if self.completed else None
        return dict(instrument=inst(),generation=1,as_of_utc=self.now.isoformat(),
            completed=self.completed[:],provisional=p,feed=dict(connection="connected",
                freshness="fresh" if age is not None and age<=90 else "stale",
                max_completed_age_seconds=90,reason=None))
    def close(self): pass

class MockREST:
    def __init__(self, clock,rows): self.clock=clock; self.rows=rows
    def search_contracts(self,**kw):
        return [dict(id=CID,name="MNQZ26",symbolId="F.US.MNQ",activeContract=True,tickSize=.25,tickValue=.5)]
    def authenticate(self): return "mock-token"
    def invalidate(self): pass
    def retrieve_bars(self,*,start_time,end_time,**kw):
        return [r for r in self.rows if start_time<=datetime.fromisoformat(r["t"])<end_time]

class MockHub:
    def __init__(self,token,source): self.source=source; self.closed=False
    def subscribe(self,contract_id): self.cid=contract_id
    def poll(self):
        if self.source.interrupted: raise FeedError("market_data_replaced")
        t=self.source.now
        return "GatewayTrade",[self.cid,dict(symbolId="F.US.MNQ",timestamp=t.isoformat(),price=20000,volume=1,type=0)],t
    def close(self): self.closed=True

class Mock:
    def __init__(self):
        rows,self.gaps=history(); self.now=FIRST; self.elapsed=0; self.interrupted=False
        self.manager=ConnectionManager(MockREST(lambda:self.now,rows),
            hub_factory=lambda token:MockHub(token,self),clock=lambda:self.now,
            monotonic=lambda:self.elapsed,known_closed_gaps=self.gaps)
    def step(self):
        self.now+=timedelta(seconds=30); self.elapsed+=30; self.manager.step()
    def view(self): return self.manager.view()
    def close(self): self.manager.close()
