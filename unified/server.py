"""Loopback-only unified synthetic Trade Alerts app. No live or order interfaces."""
from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from standalone.tools import calculate
from unified.scoping import scoped_html
from unified.market_data import MarketDataService, MarketDataUnavailable, SOURCES, CONSUMERS
from standalone_mvp3.mvp3 import Workbench
from standalone_mvp3.server import handler_for

ROOT = Path(__file__).resolve().parents[1]
MAX_BODY = 1_200_000
M05 = ROOT / "standalone" / "m05"
sys.path.insert(0, str(M05))
from monitor import Monitor, fixture  # noqa: E402
from snr_panel import panel  # noqa: E402

MODULES = ("M01", "M02", "M03", "M04", "M05", "M06", "M07")


def m05_snapshot(query):
    family = query.get("family", ["reversal"])[0]
    scenario = query.get("scenario", ["normal"])[0]
    direction = int(query.get("direction", ["1"])[0])
    n = int(query.get("n", ["0"])[0])
    if family not in ("reversal", "continuation") or scenario not in (
        "normal", "invalidated", "expiry", "stale"
    ) or direction not in (-1, 1) or not 0 <= n <= 5:
        raise ValueError("invalid M05 replay parameters")
    bars = fixture(family, scenario, direction)
    monitor = Monitor(family, direction)
    for candle in bars[:n]:
        monitor.consume(candle)
    return dict(
        monitor.snapshot(), total=len(bars), bars=bars[:n],
        snr=panel(bars[min(n, len(bars)) - 1]["i"] if n else 0),
    )


def handler_for_unified(workbench, *, port=8870, market=None):
    """Mount M06/M07 on the same Workbench, adapting their existing handlers."""
    journal = handler_for(workbench, mode="journal", port=port)
    analytics = handler_for(workbench, mode="analytics", port=port)
    market = market or MarketDataService("synthetic")

    class Handler(journal):
        def log_message(self, *_):
            pass

        def _headers(self, code, length, kind="application/json; charset=utf-8"):
            """Preserve original MVP3 response semantics; allow same-origin module frames."""
            self.send_response(code)
            for name, value in (
                ("Content-Type", kind), ("Content-Length", str(length)),
                ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy", "no-referrer"), ("X-Frame-Options", "SAMEORIGIN"),
                ("Content-Security-Policy", "frame-ancestors 'self'; object-src 'none'; base-uri 'none'"),
            ):
                self.send_header(name, value)
            self.end_headers()

        def headers_for(self, code, kind, body):
            self.send_response(code)
            for key, value in (
                ("Content-Type", kind), ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                ("X-Frame-Options", "SAMEORIGIN"), ("Referrer-Policy", "no-referrer"),
                ("Content-Security-Policy", "default-src 'self' 'unsafe-inline'; "
                 "connect-src 'self'; img-src 'self' data:; object-src 'none'; "
                 "frame-ancestors 'self'; base-uri 'none'"),
            ):
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def respond(self, obj, code=200):
            self.headers_for(code, "application/json; charset=utf-8",
                             json.dumps(obj, allow_nan=False).encode("utf-8"))

        def _local(self):
            return self.local_host()

        def _write_allowed(self):
            return self.local_host() and self.local_origin()

        def local_host(self):
            return self.headers.get("Host", "") in (
                f"127.0.0.1:{port}", f"localhost:{port}")

        def local_origin(self):
            return self.headers.get("Origin") in (
                None, f"http://127.0.0.1:{port}", f"http://localhost:{port}")

        def delegate(self, cls, method, path):
            """Reuse standalone M06/M07 endpoint implementation without HTTP forwarding."""
            original_path = self.path
            self.path = path
            try:
                getattr(cls, method)(self)
            finally:
                self.path = original_path

        def do_GET(self):
            if not self.local_host():
                return self.respond({"error": "loopback host required"}, 403)
            route = urlsplit(self.path)
            path = route.path
            if path in ("/", "/index.html"):
                return self.headers_for(
                    200, "text/html; charset=utf-8",
                    (ROOT / "unified" / "index.html").read_bytes())
            if path == "/api/health":
                status = market.status()
                return self.respond({"service": "trade-alerts-unified",
                                     "modules": MODULES, "mode": status["source"],
                                     "provider_enabled": status["provider_enabled"],
                                     "provider_activated": status["provider_activated"],
                                     "orders_enabled": False})
            if path == "/api/market-data/status":
                return self.respond(market.status())
            parts = path.strip("/").split("/")
            if len(parts) >= 2 and parts[0] == "modules" and parts[1] in MODULES:
                module = parts[1]
                inner = "/" + "/".join(parts[2:])
                if inner == "/":
                    file = (ROOT / "standalone" / ("visual.html" if module in MODULES[:4]
                            else "m05/index.html") if module in MODULES[:5]
                            else ROOT / "standalone_mvp3" /
                            ("journal.html" if module == "M06" else "analytics.html"))
                    body = file.read_text(encoding="utf-8")
                    if module in MODULES[:4]:
                        body = body.replace("__MODULE__", module)
                    body = scoped_html(body, module)
                    return self.headers_for(200, "text/html; charset=utf-8",
                                            body.encode("utf-8"))
                if module == "M05" and inner == "/snapshot":
                    try:
                        return self.respond(m05_snapshot(parse_qs(route.query)))
                    except (ValueError, TypeError, KeyError) as exc:
                        return self.respond({"error": str(exc)}, 400)
                if module in ("M06", "M07"):
                    delegate = journal if module == "M06" else analytics
                    return self.delegate(delegate, "do_GET",
                                         inner + ("?" + route.query if route.query else ""))
            return self.respond({"error": "not found"}, 404)

        def do_POST(self):
            if not self.local_host() or not self.local_origin():
                return self.respond({"error": "loopback host/origin required"}, 403)
            parts = urlsplit(self.path).path.strip("/").split("/")
            if len(parts) < 3 or parts[0] != "modules" or parts[1] not in MODULES:
                return self.respond({"error": "not found"}, 404)
            module = parts[1]
            inner = "/" + "/".join(parts[2:])
            if module in MODULES[:4] and inner == "/calculate":
                try:
                    if not self.headers.get("Content-Type", "").startswith("application/json"):
                        return self.respond({"error": "JSON required"}, 415)
                    size = int(self.headers.get("Content-Length", "0"))
                    if size < 1 or size > MAX_BODY:
                        return self.respond({"error": "request size invalid"}, 413)
                    payload = json.loads(self.rfile.read(size))
                    if payload is not None and not isinstance(payload, dict):
                        raise ValueError("canonical object or null required")
                    if payload is None and module in CONSUMERS:
                        try:
                            return self.respond(market.calculate(module))
                        except MarketDataUnavailable as exc:
                            return self.respond({"error": "market data unavailable",
                                                 "reason": str(exc)}, 503)
                    return self.respond(calculate(module, payload))
                except (KeyError, TypeError, ValueError) as exc:
                    return self.respond({"error": str(exc)}, 400)
                except Exception:
                    return self.respond({"error": "calculation failed"}, 500)
            if module in ("M06", "M07"):
                delegate = journal if module == "M06" else analytics
                return self.delegate(delegate, "do_POST", inner)
            return self.respond({"error": "not found"}, 404)

    return Handler


def main(argv=None):
    parser = argparse.ArgumentParser(description="Synthetic M01–M07 unified dashboard")
    parser.add_argument("--port", type=int, default=8870)
    parser.add_argument("--data-dir", type=Path,
                        default=Path.home() / ".trade-alerts" / "unified")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--source", choices=SOURCES, default="synthetic",
                        help="shared read-only market data source (default synthetic)")
    args = parser.parse_args(argv)
    if not 1024 <= args.port <= 65535:
        parser.error("port must be 1024–65535")
    with Workbench(args.data_dir) as workbench:
        if args.demo and not workbench.replay_sessions():
            from examples.live_first_market_replay import populate
            populate(workbench.storage)
        market = MarketDataService(args.source)
        try:
            with ThreadingHTTPServer(("127.0.0.1", args.port), handler_for_unified(
                    workbench, port=args.port, market=market)) as server:
                print(f"Unified app ({args.source}, read-only, orders disabled): "
                      f"http://127.0.0.1:{args.port}", flush=True)
                if args.source != "synthetic":
                    print("ProjectX practice feed PREPARED, NOT ACTIVATED. "
                          "See docs/PHASE2_SHARED_MARKET_DATA.md.", flush=True)
                server.serve_forever()
        finally:
            market.close()


if __name__ == "__main__":
    main()
