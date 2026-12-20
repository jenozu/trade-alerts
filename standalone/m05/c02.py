from fractions import Fraction as F
from datetime import datetime,time
from zoneinfo import ZoneInfo
import json

def evaluate(op,a):
 d=a.get('d',1)
 if op=='window': return time(9,30)<=datetime.fromisoformat(a['ts']).astimezone(ZoneInfo('America/New_York')).time()<time(10,30)
 if op=='break': return d*(a['close']-a['level'])>1 and a['known']<=a['at'] and a['completed']
 if op=='pivot':
  n=a['n']; i=a['i']; v=a['values']; k=a['known']; return i>=n and i+n<min(len(v),k+1) and all(d*v[i]>d*v[j] for j in range(i-n,i+n+1) if j!=i)
 if op=='sweep': return d*(a['level']-a['extreme'])>=1 and d*(a['close']-a['level'])>0 and a['known']<=a['at']
 if op=='displacement':
  if a['atr'] is None or a['median'] is None:return None
  r=a['high']-a['low']; b=d*(a['close']-a['open']); return r>0 and b>0 and 5*b>=4*a['atr'] and 5*b>=9*a['median'] and 4*(a['close']-a['low'] if d==1 else a['high']-a['close'])>=3*r
 if op=='sequence':
  t=a['times']; return (t[0]<t[1]<=t[2]<t[3] if a['family']=='reversal' else t[0]<t[1]<t[2]<t[3]) and a['linked'] and max(t)<=a['asof']
 if op=='fvg': return d*(a['third']-a['first'])>=1 and a['linked'] and a['completed'] and a['known']<=a['at']
 if op=='retest': return 1<=a['age']<=20 and a['penetration']>0 and d*(a['close']-a['far'])>0 and not a['previous_full']
 if op=='stop': return d*(a['extreme']-a['stop'])<=0
 if op=='risk': return None if a['stop'] is None else 0<d*(a['edge']-a['stop'])<=100
 if op=='room': return str(F(d*(a['obstacle']-a['edge']),d*(a['edge']-a['stop']))) if d*(a['edge']-a['stop'])>0 else None
 if op=='snr': return None if not a['completed'] or not a['atr'] else (1 if 4*a['delta']>5*a['atr'] else -1 if 4*a['delta']<-5*a['atr'] else 0)
 if op=='alignment': return None if None in a['values'] else 'neutral' if set(a['values'])=={0} else 'aligned' if len(set(a['values']))==1 else 'mixed'
 if op=='eq': return None if a['range'] is None else a['range'][0]<=a['zone'][0]<=a['zone'][1]<=a['range'][1] and (2*a['zone'][1]<sum(a['range']) if d==1 else 2*a['zone'][0]>sum(a['range']))
 if op=='ready': return False # hard offline interlock
 if op=='ordering': return a['submit']<a['observation'] and a['receipt']<=a['observation']
 if op=='ambiguous': return None if a['stop'] and a['target'] else 'stop' if a['stop'] else 'target' if a['target'] else 'none'
 if op=='excursion': return [max(0,d*(a['favorable']-a['entry'])),max(0,d*(a['entry']-a['adverse']))]
 if op=='transport': return False
 raise ValueError(op)

if __name__=='__main__':
 from pathlib import Path
 fixtures=json.loads(Path(__file__).with_name('fixtures.json').read_text()); failures=[]
 for f in fixtures:
  actual=evaluate(f['op'],f['input'])
  if actual!=f['expected']: failures.append((f['id'],actual,f['expected']))
 print(json.dumps({'total':len(fixtures),'passed':len(fixtures)-len(failures),'failures':failures},indent=2)); raise SystemExit(bool(failures))
