"""M01-M05 acceptance check for an ALREADY ACTIVATED practice feed.
It cannot activate anything. Results contain no prices, credentials or identifiers."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from unified.build_info import build_info

REPORT = Path.home() / ".trade-alerts" / "logs" / "practice-check.json"
TIMEFRAMES = ("1m", "5m", "15m", "30m", "1h", "4h")
# Reasons an M02 window may be withheld without the feed being at fault. Any other
# (missing minutes above all) fails the check.
EXPECTED_WITHHELD = ("not_started_or_no_completed_minute", "approved_closure_intersects_window")


def _call(url, body=None):
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def evaluate(status, results):
    """Return {check: (passed, detail)}."""
    checks = {
        "feed": (status.get("connection") == "connected" and status.get("reason") == "streaming",
                 f"{status.get('connection')}, {status.get('reason')}, "
                 f"{status.get('completed_count')} completed minutes"),
        "safety": (status.get("orders_enabled") is False and status.get("read_only") is True,
                   "read-only, orders disabled"),
    }
    for module, (code, body) in results.items():
        source = (body.get("market_data") or {}).get("source")
        ok = code == 200 and source == "projectx-practice"
        detail = f"HTTP {code}, source={source}"
        if not ok:
            detail += f", {body.get('reason') or body.get('error')}"
        elif module == "M01":
            missing = [tf for tf in TIMEFRAMES
                       if (body["completed"].get(tf) or {}).get("value") is None]
            ok = not missing
            detail += (f", no SNR yet for {', '.join(missing)}" if missing
                       else ", SNR on all 6 timeframes")
        elif module == "M03":
            ok = body.get("sections") is not None
            detail += f", report={body.get('status')}" if ok else f", {body.get('reason')}"
        elif module == "M05":
            ok = body.get("context_current") is True and body.get("entry_eligible") is False
            detail += (f", context current={body.get('context_current')}"
                       ", setup confirmation unavailable")
        else:
            ok = body.get("fresh") is True
            detail += f", fresh={body.get('fresh')}"
            if module == "M02":
                windows = body.get("readiness") or {}
                ready = {k: v.get("status") in ("final", "developing") for k, v in windows.items()}
                ok = ok and any(ready.values()) and all(
                    ready[k] or v.get("reason") in EXPECTED_WITHHELD for k, v in windows.items())
                detail += "".join(f", {k}={v.get('status') if ready[k] else v.get('reason')}"
                                  for k, v in windows.items())
            if module == "M04":
                ok = ok and bool(body.get("drawings"))
                detail += f", {len(body.get('drawings') or [])} drawings"
        checks[module] = (ok, detail)
    return checks


def run(url, *, timeout=180, report=REPORT):
    print(f"\nChecking M01-M05 against practice data (up to {timeout} seconds)...",
          flush=True)
    deadline, checks, seconds = time.monotonic() + timeout, {}, {}

    def calculate(module):
        start = time.monotonic()
        response = (_call(f"{url}/modules/M05/context") if module == "M05"
                    else _call(f"{url}/modules/{module}/calculate", b"null"))
        seconds[module] = time.monotonic() - start
        return response
    while True:
        expired = time.monotonic() >= deadline
        try:
            _, status = _call(url + "/api/market-data/status")
            if not status.get("provider_activated"):
                print("Practice feed is not activated; nothing checked.", flush=True)
                return False
            if status.get("reason") == "streaming" or expired:
                checks = evaluate(status, {m: calculate(m) for m in ("M01", "M02", "M03", "M04", "M05")})
                for module, spent in seconds.items():
                    ok, detail = checks[module]
                    checks[module] = (ok, f"{detail}, {spent:.1f}s")
        except (OSError, ValueError) as exc:
            checks = {"server": (False, type(exc).__name__)}
        passed = bool(checks) and all(ok for ok, _ in checks.values())
        if passed or expired:
            break
        time.sleep(min(3, max(0, deadline - time.monotonic())))
    for name, (ok, detail) in checks.items():
        print(f"  {'PASS' if ok else 'FAIL'}  {name}: {detail}", flush=True)
    print("PASS: practice data reached M01 to M05." if passed else
          "NOT PASSED: see the FAIL lines. If MNQ is closed, try again in market hours.", flush=True)
    print("The check is finished. The app and feed keep running until you close this window.",
          flush=True)
    try:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(dict(
            checked_at_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            build=build_info(), passed=passed,
            checks={k: dict(passed=ok, detail=d) for k, (ok, d) in checks.items()}),
            indent=2), encoding="utf-8")
        print(f"Report: {report}", flush=True)
    except OSError:
        pass
    return passed
