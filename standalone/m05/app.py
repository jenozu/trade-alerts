from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse,parse_qs
from pathlib import Path
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from monitor import Monitor,fixture
from snr_panel import panel
class Handler(BaseHTTPRequestHandler):
 def do_GET(self):
  u=urlparse(self.path)
  if u.path=='/':data=Path(__file__).with_name('index.html').read_bytes();typ='text/html'
  elif u.path=='/snapshot':
   q=parse_qs(u.query)
   try:
    f=q.get('family',['reversal'])[0]; s=q.get('scenario',['normal'])[0]; d=int(q.get('direction',['1'])[0]); n=int(q.get('n',['0'])[0])
    if f not in ('reversal','continuation') or s not in ('normal','invalidated','expiry','stale') or d not in (-1,1) or not 0<=n<=5:raise ValueError()
   except ValueError:self.send_error(400);return
   m=Monitor(f,d); rows=fixture(f,s,d)
   for b in rows[:n]:m.consume(b)
   data=json.dumps(dict(m.snapshot(),total=len(rows),bars=rows[:n],snr=panel(rows[min(n,len(rows))-1]['i'] if n else 0))).encode();typ='application/json'
  else:self.send_error(404);return
  self.send_response(200);self.send_header('Content-Type',typ);self.end_headers();self.wfile.write(data)
if __name__=='__main__':
 print('M05: http://127.0.0.1:8055',flush=True);ThreadingHTTPServer(('127.0.0.1',8055),Handler).serve_forever()
