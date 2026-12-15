"""Sustained read-only observation of the local live dashboard API (loopback only).
Records counts/states/timings only -- no prices are written."""
import json, sys, time, urllib.request, subprocess, statistics
from collections import Counter
MIN = float(sys.argv[1]) if len(sys.argv) > 1 else 15
def get(p):
    t = time.perf_counter()
    v = json.loads(urllib.request.urlopen("http://127.0.0.1:8765" + p, timeout=15).read())
    return v, (time.perf_counter() - t) * 1000
def proc():
    # python processes serving the app: CPU seconds + working set
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | ? { $_.CommandLine -like '*live_first_app*' } | % { $p=Get-Process -Id $_.ProcessId; '{0} {1} {2}' -f $_.ProcessId,$p.CPU,$p.WorkingSet64 }"],
        capture_output=True, text=True).stdout.split()
    vals = [out[i:i+3] for i in range(0, len(out), 3)]
    return sum(float(v[1]) for v in vals), max(int(v[2]) for v in vals), len(vals)
c0, m0, n = proc(); t0 = time.time()
d0 = get("/api/health")[0].get("feed_diagnostics", {})
status, gates, fresh, ms, api, mem = Counter(), Counter(), Counter(), [], [], [m0]
completed_seen, prov_changes, last_c, last_p, blanks = set(), 0, None, None, 0
end = time.time() + MIN * 60
while time.time() < end:
    v, lat = get("/api/state"); api.append(lat)
    status[v.get("status")] += 1
    b = v.get("bundle")
    if not b: blanks += 1
    else:
        disp = v.get("display") or {}
        gates[(disp.get("analysis_gate") or {}).get("state")] += 1
        pf = disp.get("provider_feed") or {}
        fresh[f"{pf.get('connection')}/{pf.get('freshness')}"] += 1
        ms.append(b.get("processing_ms", 0))
        s = b["snapshot"]; c = s["last_completed_candle"]; p = s["provisional_candle"]
        if c: completed_seen.add(c["open_utc"])
        key = p and (p["open_utc"], p["close"], p["high"], p["low"])
        if key != last_p: prov_changes += 1; last_p = key
    if len(api) % 6 == 0:
        mem.append(proc()[1])
    time.sleep(5)
c1, m1, _ = proc(); el = time.time() - t0
d1 = get("/api/health")[0].get("feed_diagnostics", {})
print(json.dumps(dict(
    minutes=round(el / 60, 1), samples=len(api), blank_bundles=blanks,
    status=dict(status), analysis_gate=dict(gates), provider_feed=dict(fresh),
    completed_minutes_advanced=len(completed_seen), provisional_updates_seen=prov_changes,
    processing_ms=dict(median=round(statistics.median(ms)), p95=round(sorted(ms)[int(len(ms)*.95)-1]), max=round(max(ms))) if ms else None,
    api_ms=dict(median=round(statistics.median(api)), max=round(max(api))),
    cpu_percent_one_core=round((c1 - c0) / el * 100, 1), working_set_mb=dict(start=round(m0/2**20), max=round(max(mem)/2**20)),
    app_processes=n,
    feed_start=d0, feed_end=d1,
    quotes=d1.get("quotes", 0) - d0.get("quotes", 0), trades=d1.get("trades", 0) - d0.get("trades", 0)), indent=1))
