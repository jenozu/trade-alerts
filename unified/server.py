"""Loopback-only unified synthetic Trade Alerts app. No live or order interfaces."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import socket
import sys
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from standalone.tools import calculate
from unified.build_info import build_info, describe
from unified.scoping import scoped_html
from unified.market_data import MarketDataService, MarketDataUnavailable, SOURCES, CONSUMERS
from standalone_mvp3.mvp3 import Workbench
from standalone_mvp3.server import handler_for

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA = Path.home() / ".trade-alerts" / "unified"
MAX_BODY = 1_200_000
M05 = ROOT / "standalone" / "m05"
sys.path.insert(0, str(M05))
from monitor import Monitor, fixture  # noqa: E402
from snr_panel import panel  # noqa: E402

MODULES = ("M01", "M02", "M03", "M04", "M05", "M06", "M07")


class ClientWriter:
    """Response stream for one connection. A client that left (tab changed, page
    reloaded) cannot be answered: drop the response and every later write. Raising
    here made handlers answer the dead connection again with an error response."""

    def __init__(self, stream, handler):
        self._stream, self._handler, self.gone = stream, handler, False

    def write(self, data):
        if not self.gone:
            try:
                return self._stream.write(data)
            except ConnectionError:
                self.gone = self._handler.close_connection = True
        return len(data)

    def flush(self):
        if not self.gone:
            try:
                self._stream.flush()
            except ConnectionError:
                self.gone = self._handler.close_connection = True

    def __getattr__(self, name):
        return getattr(self._stream, name)


class JournalInUse(RuntimeError):
    """Another process holds this data directory's writer lock."""


class UnifiedServer(ThreadingHTTPServer):
    """Exclusive port owner. On Windows, http.server's SO_REUSEADDR lets two servers
    share one port, so an old instance could silently answer for a new one."""
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def journal_id(data_dir):
    """Comparable identity of a data directory without exposing its path."""
    return hashlib.sha256(str(Path(data_dir).resolve()).lower().encode()).hexdigest()[:12]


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


def handler_for_unified(workbench, *, port=8870, market=None, identity=None):
    """Mount M06/M07 on the same Workbench, adapting their existing handlers."""
    journal = handler_for(workbench, mode="journal", port=port)
    analytics = handler_for(workbench, mode="analytics", port=port)
    market = market or MarketDataService("synthetic")
    identity = identity or {}

    class Handler(journal):
        def log_message(self, *_):
            pass

        def setup(self):
            super().setup()
            self.wfile = ClientWriter(self.wfile, self)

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
                                     "orders_enabled": False,
                                     "build": build_info(), **identity})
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
                if module == "M05" and inner == "/context":
                    if market.source == "synthetic":
                        return self.respond({"market_data": {"source": "synthetic"}})
                    return self.calculated(module, lambda: market.calculate(module))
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

        def calculated(self, module, work):
            try:
                result = work()
            except MarketDataUnavailable as exc:
                return self.respond({"error": "market data unavailable", "reason": str(exc)}, 503)
            except (KeyError, TypeError, ValueError) as exc:
                return self.respond({"error": str(exc)}, 400)
            except Exception as exc:
                # Type only: messages could carry provider text or prices.
                print(f"{module} calculation failed: {type(exc).__name__}",
                      file=sys.stderr, flush=True)
                return self.respond({"error": "calculation failed"}, 500)
            return self.respond(result)

        def do_POST(self):
            """Read the bounded body first. Rejecting with it unread makes Windows reset
            the connection, so the client can lose the 403/404 response."""
            size = self.headers.get("Content-Length", "")
            stream = self.rfile
            if size.isascii() and size.isdigit() and int(size) <= MAX_BODY:
                self.connection.settimeout(30)
                try:
                    self.rfile = io.BytesIO(stream.read(int(size)))
                except TimeoutError:
                    self.close_connection = True
                    return
            try:
                self.handle_post()
            finally:
                self.rfile = stream

        def handle_post(self):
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
                except (KeyError, TypeError, ValueError) as exc:
                    return self.respond({"error": str(exc)}, 400)
                shared = payload is None and module in CONSUMERS
                return self.calculated(module, lambda: market.calculate(module) if shared
                                       else calculate(module, payload))
            if module in ("M06", "M07"):
                delegate = journal if module == "M06" else analytics
                return self.delegate(delegate, "do_POST", inner)
            return self.respond({"error": "not found"}, 404)

    return Handler


def open_workbench(data_dir, demo=False):
    from src.session_storage import RecordingError
    try:
        workbench = Workbench(data_dir)
    except RecordingError as exc:
        if "another recorder" in str(exc):
            raise JournalInUse(str(exc)) from None
        raise
    try:
        if demo and not workbench.replay_sessions():
            from examples.live_first_market_replay import populate
            populate(workbench.storage)
    except BaseException:
        workbench.close()
        raise
    return workbench


def serve(server, workbench, market, data_dir, on_start=None):
    """Serve on an already-bound UnifiedServer until interrupted."""
    build_info()  # capture first, so later file edits cannot relabel this process
    instance_id = uuid.uuid4().hex
    server.RequestHandlerClass = handler_for_unified(
        workbench, port=server.server_address[1], market=market,
        identity=dict(instance_id=instance_id, journal_id=journal_id(data_dir),
                      started_at_utc=datetime.now(timezone.utc).isoformat(timespec="seconds")))
    if on_start:
        on_start(instance_id)
    server.serve_forever()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Synthetic M01–M07 unified dashboard")
    parser.add_argument("--port", type=int, default=8870)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--source", choices=SOURCES, default="synthetic",
                        help="shared read-only market data source (default synthetic)")
    args = parser.parse_args(argv)
    if not 1024 <= args.port <= 65535:
        parser.error("port must be 1024–65535")
    try:
        server = UnifiedServer(("127.0.0.1", args.port), BaseHTTPRequestHandler)
    except OSError:
        print(f"FAIL: port {args.port} is already in use. Close the other program or "
              "choose another --port.", file=sys.stderr, flush=True)
        return 3
    with server:
        try:
            workbench = open_workbench(args.data_dir, args.demo)
        except JournalInUse:
            print("FAIL: this journal is open in another Trade Alerts process. Close it first.",
                  file=sys.stderr, flush=True)
            return 4
        with workbench:
            market = MarketDataService(args.source)
            try:
                print(f"Unified app {describe(build_info())} ({args.source}, read-only, "
                      f"orders disabled): http://127.0.0.1:{args.port}", flush=True)
                if args.source != "synthetic":
                    print("ProjectX practice feed PREPARED, NOT ACTIVATED. "
                          "See docs/PHASE2_SHARED_MARKET_DATA.md.", flush=True)
                serve(server, workbench, market, args.data_dir)
            finally:
                market.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
