"""Independent synthetic tools. Run python -m standalone.tools M01."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from copy import deepcopy

def calculate(module, payload=None):
    if module == "M01":
        from src.signed_snr import build_multitimeframe_signed_snr
        from tests.test_signed_snr import bars, halts, instrument, TIMEFRAMES
        if payload is None:
            rows = {tf: bars(tf, step=1) for tf in TIMEFRAMES}
            payload = dict(candles_by_timeframe=rows, instrument=instrument(),
                as_of_utc=rows["4h"][-1]["close_utc"],
                known_closed_gaps_by_timeframe={"4h": halts(rows["4h"])})
        return build_multitimeframe_signed_snr(**payload)
    if module in ("M02", "M04"):
        from src.independent_chart_levels import calculate_chart_levels
        from tests.test_independent_chart_levels import minutes, fresh, et, INST, CONFIG
        if payload is None:
            cutoff = "2026-12-14T09:30"
            rows = minutes("2026-12-11T09:30","2026-12-11T16:00") + minutes("2026-12-13T18:00",cutoff)
            payload = dict(candles=rows, instrument=INST, session_id="standalone-demo",
                as_of_utc=et(cutoff).isoformat(), sessions_config=CONFIG, feed=fresh(cutoff,rows))
        result = calculate_chart_levels(**payload)
        return result if module == "M02" else dict(fresh=result["fresh"], drawings=result["drawings"])
    if module == "M03":
        from src.premarket_scenario_report import build_scenario_report
        from tests.test_premarket_scenario_report import inputs
        return build_scenario_report(inputs() if payload is None else payload)
    raise ValueError("Unknown module")

def handler(module):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            page = """<!doctype html><meta charset=utf-8><title>Standalone tool</title>
<style>body{font:16px system-ui;max-width:1000px;margin:40px auto;padding:20px;background:#101827;color:#eee}textarea,pre{width:100%;background:#202b3c;color:#eee;padding:12px;white-space:pre-wrap}button{padding:12px;margin:8px}</style>
<h1>MODULE — standalone synthetic / saved snapshot</h1><p>No live connection or orders. Paste canonical JSON or leave blank for demo.</p>
<textarea id="input" rows="8"></textarea><button onclick="run()">Calculate</button><pre id="out"></pre>
<script>async function run(){try{let r=await fetch('/calculate',{method:'POST',headers:{'Content-Type':'application/json'},body:document.getElementById('input').value||'null'});document.getElementById('out').textContent=JSON.stringify(await r.json(),null,2)}catch(e){document.getElementById('out').textContent=String(e)}}run()</script>""".replace("MODULE",module)
            self.send_response(200); self.send_header("Content-Type","text/html; charset=utf-8"); self.end_headers(); self.wfile.write(page.encode())
        def do_POST(self):
            try:
                if self.path != "/calculate": raise ValueError("Unknown endpoint")
                n=int(self.headers.get("Content-Length",0))
                if n>10000000: raise ValueError("Input too large")
                result=calculate(module,json.loads(self.rfile.read(n)))
                code=200
            except Exception as exc:
                result={"error":str(exc)}; code=400
            self.send_response(code); self.send_header("Content-Type","application/json"); self.end_headers(); self.wfile.write(json.dumps(result).encode())
    return Handler

if __name__ == "__main__":
    p=argparse.ArgumentParser(); p.add_argument("module",choices=["M01","M02","M03","M04"]); p.add_argument("--demo",action="store_true"); p.add_argument("--port",type=int)
    a=p.parse_args()
    if a.demo: print(json.dumps(calculate(a.module),indent=2))
    else:
        port=a.port or 8810+int(a.module[1:])
        print(f"http://127.0.0.1:{port}",flush=True)
        ThreadingHTTPServer(("127.0.0.1",port),handler(a.module)).serve_forever()
