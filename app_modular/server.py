from __future__ import annotations

import json
import math
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
TIMEFRAMES = ("1m", "5m", "15m", "30m", "1h", "4h")
THRESHOLD = 1.25


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(dt):
    return dt.isoformat().replace("+00:00", "Z")


def signed_snr(bars, period=14):
    """Original signed SNR: (close-close[14]) / Wilder ATR(14)."""
    if len(bars) < period + 1:
        return None
    trs = []
    prev = None
    for b in bars:
        tr = b["high"] - b["low"] if prev is None else max(
            b["high"] - b["low"], abs(b["high"] - prev), abs(b["low"] - prev)
        )
        trs.append(tr)
        prev = b["close"]
    atr = sum(trs[:period]) / period
    atrs = [None] * (period - 1) + [atr]
    for tr in trs[period:]:
        atr = ((atr * (period - 1)) + tr) / period
        atrs.append(atr)
    current = bars[-1]
    anchor = bars[-period - 1]
    value = (current["close"] - anchor["close"]) / atrs[-1] if atrs[-1] else None
    return value


def direction(value):
    if value is None:
        return "unavailable"
    if value > THRESHOLD:
        return "bullish"
    if value < -THRESHOLD:
        return "bearish"
    return "neutral"


def synthetic_bars(minutes=240, start=None):
    start = start or (utc_now() - timedelta(minutes=minutes))
    out = []
    price = 18500.0
    for i in range(minutes):
        wave = math.sin(i / 17) * 3.5 + math.sin(i / 43) * 2.0
        drift = 0.055 if i > minutes * 0.55 else 0.018
        close = round(price + drift + wave * 0.08, 2)
        high = round(max(price, close) + 1.25 + abs(math.sin(i)) * 0.5, 2)
        low = round(min(price, close) - 1.25 - abs(math.cos(i)) * 0.5, 2)
        out.append({"time": iso(start + timedelta(minutes=i)), "open": round(price, 2), "high": high, "low": low, "close": close})
        price = close
    return out


def aggregate(bars, size):
    result = []
    for i in range(0, len(bars), size):
        chunk = bars[i:i + size]
        if len(chunk) < size:
            continue
        result.append({"time": chunk[0]["time"], "open": chunk[0]["open"], "high": max(x["high"] for x in chunk), "low": min(x["low"] for x in chunk), "close": chunk[-1]["close"]})
    return result


def snr_readings():
    one = synthetic_bars(1200)
    result = []
    for tf, size in (("1m", 1), ("5m", 5), ("15m", 15), ("30m", 30), ("1h", 60), ("4h", 240)):
        bars = aggregate(one, size)
        value = signed_snr(bars)
        prior = signed_snr(bars[:-1]) if len(bars) > 15 else None
        three_back = signed_snr(bars[:-3]) if len(bars) > 17 else None
        result.append({"timeframe": tf, "value": None if value is None else round(value, 6), "direction": direction(value), "change": None if value is None or prior is None else round(value-prior, 6), "slope": None if value is None or three_back is None else round((value-three_back)/3, 6), "status": "completed", "availability": "available" if value is not None else "warmup"})
    low = [x for x in result if x["timeframe"] in ("1m", "5m", "15m")]
    high = [x for x in result if x["timeframe"] in ("30m", "1h", "4h")]
    def align(group):
        ds = {x["direction"] for x in group}
        return "aligned bullish" if ds == {"bullish"} else "aligned bearish" if ds == {"bearish"} else "mixed"
    return {"threshold": THRESHOLD, "readings": result, "alignment": {"intraday": align(low), "higher_timeframe": align(high)}}


def market_context():
    p = 18550.0
    return {"instrument": "MNQ synthetic practice", "contract": "SYNTH:MNQ:DEMO", "freshness": "fresh synthetic", "levels": [
        {"label": "PDH", "kind": "previous day high", "price": p + 42.0, "status": "validated"},
        {"label": "PDL", "kind": "previous day low", "price": p - 38.0, "status": "validated"},
        {"label": "LOH", "kind": "London high", "price": p + 28.0, "status": "validated"},
        {"label": "LOL", "kind": "London low", "price": p - 24.0, "status": "validated"},
        {"label": "ONH", "kind": "overnight high", "price": p + 19.0, "status": "validated"},
        {"label": "ONL", "kind": "overnight low", "price": p - 17.0, "status": "validated"},
        {"label": "PMH", "kind": "premarket high", "price": p + 14.0, "status": "validated"},
        {"label": "PML", "kind": "premarket low", "price": p - 13.0, "status": "validated"},
        {"label": "R1", "kind": "significant resistance", "price": p + 9.0, "status": "validated"},
        {"label": "S1", "kind": "significant support", "price": p - 8.0, "status": "validated"},
    ]}


def premarket():
    snr = snr_readings()
    return {"as_of": iso(utc_now()), "mode": "informational synthetic analysis", "higher_timeframe": "Mixed directional evidence; wait for fresh confirmation.", "intraday": snr["alignment"]["intraday"], "preferred": {"scenario": "Continuation only after confirmed acceptance beyond a validated level.", "confirmation": ["fresh completed candle", "directional SNR remains available", "level acceptance"]}, "alternative": {"scenario": "Reversal only after validated sweep and owner-approved reversal conditions.", "confirmation": ["sweep evidence", "displacement evidence", "invalidation level defined"]}, "invalidation": "Any scenario is invalidated by stale data, contract mismatch, or loss of its confirming condition.", "withheld": ["unapproved strategy cases", "automatic entry instructions", "live provider conclusions"]}


class DrawingRegistry:
    def __init__(self):
        self._lock = threading.Lock(); self._items = {}
    def list(self):
        return list(self._items.values())
    def sync(self, levels):
        with self._lock:
            self._items = {x["label"]: {"id": "synthetic:" + x["label"], "label": x["label"], "price": x["price"], "owner": "assistant", "source": "synthetic", "protected": True} for x in levels}
            return self.list()
    def clear(self):
        with self._lock: self._items.clear()


class AppState:
    def __init__(self):
        self.drawings = DrawingRegistry(); self.journal = []; self.refreshes = 0
    def snapshot(self):
        snr = snr_readings(); context = market_context()
        return {"health": {"connection": "synthetic", "freshness": "fresh", "loopback_only": True, "orders_enabled": False, "provider_enabled": False}, "snr": snr, "context": context, "premarket": premarket(), "drawings": self.drawings.list(), "journal": self.journal, "analytics": analytics(self.journal), "monitor": monitor(snr), "refreshes": self.refreshes}


def monitor(snr):
    usable = [x for x in snr["readings"] if x["availability"] == "available"]
    return {"state": "WATCH", "setup_id": "synthetic-demo-001", "confirmation_progress": f"{len(usable)}/6 timeframes available; no automatic order execution", "invalidation": "stale feed, identity mismatch, or failed confirmation", "expiry": "session boundary or data freshness expiry"}


def analytics(journal):
    closed = [x for x in journal if x.get("status") == "closed"]
    pnls = [x["pnl"] for x in closed if isinstance(x.get("pnl"), (int, float))]
    wins = [x for x in pnls if x > 0]
    return {"sample_size": len(closed), "known_pnl": len(pnls), "win_rate": None if not pnls else round(len(wins)/len(pnls), 4), "net_pnl": None if not pnls else round(sum(pnls), 2), "drawdown": None, "limitations": "Synthetic/demo journal only; missing fees and incomplete records remain explicitly unknown."}


def make_handler(state):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_): pass
        def send_json(self, value, code=200):
            data = json.dumps(value).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
        def do_GET(self):
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                data = (STATIC / "index.html").read_bytes(); self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data); return
            if path == "/api/state": self.send_json(state.snapshot()); return
            if path == "/api/health": self.send_json(state.snapshot()["health"]); return
            self.send_json({"error": "not found"}, 404)
        def do_POST(self):
            path = urlparse(self.path).path
            size = int(self.headers.get("Content-Length", "0")); body = json.loads(self.rfile.read(size) or b"{}")
            if path == "/api/refresh": state.refreshes += 1; self.send_json({"ok": True, "refreshes": state.refreshes, "premarket": premarket()}); return
            if path == "/api/drawings/sync": self.send_json({"ok": True, "synthetic": True, "drawings": state.drawings.sync(market_context()["levels"])}); return
            if path == "/api/drawings/clear": state.drawings.clear(); self.send_json({"ok": True, "drawings": []}); return
            if path == "/api/journal":
                item = {"id": "practice-" + str(len(state.journal)+1), "category": body.get("category", "hypothetical"), "status": body.get("status", "open"), "direction": body.get("direction", "long"), "pnl": body.get("pnl"), "instrument": "SYNTH:MNQ:DEMO"}; state.journal.append(item); self.send_json({"ok": True, "item": item, "analytics": analytics(state.journal)}); return
            self.send_json({"error": "not found"}, 404)
    return Handler


def run(host="127.0.0.1", port=8765):
    state = AppState(); server = ThreadingHTTPServer((host, port), make_handler(state)); print(f"Trading assistant running at http://{host}:{port}", flush=True); server.serve_forever()

if __name__ == "__main__":
    run()
