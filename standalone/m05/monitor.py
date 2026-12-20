from c02 import evaluate

class Monitor:
 def __init__(self,family='reversal',direction=1):
  self.family=family; self.d=direction; self.stage=0; self.state='ARMED'; self.events=[]; self.last=-1; self.break_at=None
  self.steps=['Sweep','Displacement + MSS','Linked FVG','Retest hold'] if family=='reversal' else ['Displacement break','Separate acceptance','Retest hold','Micro BOS']
 def emit(self,state,i):
  self.state=state; self.events.append({'minute':i,'state':state})
 def consume(self,b):
  i=b['i']; d=self.d
  if i<=self.last or self.state in ('INVALIDATED','EXPIRED'):return
  self.last=i
  if i>=60:self.emit('EXPIRED',i);return
  if not b.get('completed') or not b.get('fresh') or b.get('known',i)>i:return
  if d*(b['close']-b['boundary'])<0:self.emit('INVALIDATED',i);return
  if self.stage==4:return
  a=dict(b,d=d,at=i,known=b['known']); s=self.stage
  if self.family=='reversal':
   ok=[lambda:evaluate('sweep',a),lambda:evaluate('displacement',a) and evaluate('break',dict(a,level=b['mss'])),lambda:evaluate('fvg',a),lambda:evaluate('retest',dict(a,age=i-self.break_at))][s]()
  else:
   ok=[lambda:evaluate('displacement',a) and evaluate('break',a),lambda:evaluate('break',a),lambda:evaluate('retest',dict(a,age=i-self.break_at)),lambda:evaluate('break',dict(a,level=b['mss']))][s]()
  if ok:
   if s==(2 if self.family=='reversal' else 0):self.break_at=i
   self.stage+=1; self.emit('STRUCTURE_CONFIRMED — ENTRY WITHHELD' if self.stage==4 else self.steps[s],i)
 def snapshot(self):return dict(state=self.state,stage=self.stage,steps=self.steps,events=self.events,entry_eligible=False,entry_activation=False)

def fixture(family,scenario,d=1):
 rows=[(98,104,96,103),(103,122,102,121),(121,125,120,124),(124,128,119,126)] if family=='reversal' else [(98,121,97,120),(120,124,119,123),(123,125,108,121),(121,140,120,139)]
 out=[]
 for i,(o,h,l,c) in enumerate(rows):
  b=dict(i=i,open=o,high=h,low=l,close=c,level=100,mss=110 if family=='reversal' else 130,extreme=l,atr=10,median=8,first=104,third=120,linked=True,completed=True,fresh=True,known=i,penetration=1,far=110,previous_full=False,boundary=90)
  if d==-1:
   for k in ('open','close','level','mss','extreme','first','third','far','boundary'):b[k]=-b[k]
   b['high'],b['low']=-l,-h
  if scenario=='stale' and i==1:b['fresh']=False
  out.append(b)
 if scenario=='invalidated':out.append(dict(out[-1],i=4,known=4,close=89*d,open=89*d,high=90*d if d==1 else -88,low=88*d if d==1 else -90))
 if scenario=='expiry':out=out[:2]+[dict(out[-1],i=60,known=60)]
 return out
