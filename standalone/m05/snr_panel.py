from datetime import datetime,timedelta,timezone
from src.live_contracts import TIMEFRAMES,session_bucket,is_scheduled_trading_minute
from src.signed_snr import build_multitimeframe_signed_snr
INSTRUMENT=dict(symbol='MNQ',contract_id='SYNTH:MNQ:DEMO',contract_name='MNQ DEMO',tick_size=.25,tick_value=.5,point_multiplier=2,currency='USD',rollover_id='demo',data_source='synthetic',metadata_verified=False)
def panel(minute):
 cutoff=datetime(2026,12,18,14,30,tzinfo=timezone.utc)+timedelta(minutes=minute)
 start=datetime(2026,12,14,0,tzinfo=timezone.utc)
 data={}; gaps={}
 for tf,period in TIMEFRAMES.items():
  rows=[]; t=start; prev=None; closed=[]
  while t<cutoff:
   bounds=session_bucket(tf,t)
   if bounds is None or not is_scheduled_trading_minute(t):
    t+=timedelta(minutes=1);continue
   a,b=bounds
   if a<t:t=b;continue
   if b>cutoff:break
   if prev and a>prev:closed.append((prev.isoformat(),a.isoformat()))
   k=len(rows); p=20000+(k%30)*.25*(1 if period<=15 else -1)
   rows.append(dict(instrument=INSTRUMENT,timeframe=tf,open_utc=a.isoformat(),close_utc=b.isoformat(),available_at_utc=b.isoformat(),received_at_utc=b.isoformat(),completed=True,open=p,high=p+.5,low=p-.5,close=p+.25,volume=100))
   prev=b;t=b
  data[tf]=rows[-40:]; gaps[tf]=closed
 return build_multitimeframe_signed_snr(data,instrument=INSTRUMENT,as_of_utc=cutoff.isoformat(),known_closed_gaps_by_timeframe=gaps,history_limit=0)
