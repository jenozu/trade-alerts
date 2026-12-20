"""Standalone, loopback-only MVP3 journal/replay/analytics HTTP workbench.

No live provider, account, chart, notifications or trading-operation integration.
Run: python -m app_modular.mvp3_server --demo
"""
from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .mvp3 import Workbench

PAGE = Path(__file__).resolve().parent / "journal.html"
PORT = 8766
MAX_BODY = 1_200_000


def handler_for(workbench, *, mode="journal", port=PORT):
    page = PAGE if mode == "journal" else PAGE.with_name("analytics.html")
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            # Never log journal text, CSV payloads or request paths.
            pass

        def _headers(self, code, length, kind="application/json; charset=utf-8"):
            self.send_response(code)
            for name, value in (
                ("Content-Type", kind), ("Content-Length", str(length)),
                ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy", "no-referrer"), ("X-Frame-Options", "DENY"),
            ):
                self.send_header(name, value)
            self.end_headers()

        def respond(self, result, code=200):
            raw = json.dumps(result, allow_nan=False).encode("utf-8")
            self._headers(code, len(raw))
            self.wfile.write(raw)

        def _local(self):
            return self.headers.get("Host", "") in (
                f"127.0.0.1:{port}", f"localhost:{port}"
            )

        def _write_allowed(self):
            origin = self.headers.get("Origin")
            return self._local() and origin in (
                None, f"http://127.0.0.1:{port}", f"http://localhost:{port}"
            )

        def do_GET(self):
            if not self._local():
                return self.respond({"error": "loopback host required"}, 403)
            route = urlsplit(self.path)
            try:
                if route.path in ("/", "/index.html"):
                    raw = page.read_bytes()
                    self._headers(200, len(raw), "text/html; charset=utf-8")
                    self.wfile.write(raw)
                elif route.path == "/api/health":
                    self.respond({"service": "mvp3", "loopback_only": True,
                                  "orders_enabled": False, "provider_enabled": False})
                elif route.path == "/api/state":
                    query = parse_qs(route.query)
                    self.respond(workbench.state(
                        category=query.get("category", ["replay"])[0],
                        group_by=query.get("group_by", [""])[0] or None))
                elif mode == "journal" and route.path == "/api/replay/sessions":
                    self.respond({"sessions": workbench.replay_sessions()})
                elif mode == "journal" and route.path == "/api/replay/view":
                    self.respond({"replay": workbench.practice_view()})
                else:
                    self.respond({"error": "not found"}, 404)
            except (KeyError, TypeError, ValueError) as exc:
                self.respond({"error": str(exc)}, 400)
            except Exception:
                self.respond({"error": "internal error"}, 500)

        def do_POST(self):
            if not self._write_allowed():
                return self.respond({"error": "loopback origin required"}, 403)
            try:
                if not self.headers.get("Content-Type", "").startswith("application/json"):
                    return self.respond({"error": "JSON required"}, 415)
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1 or length > MAX_BODY:
                    return self.respond({"error": "request size invalid"}, 413)
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("JSON object required")
                route = urlsplit(self.path).path
                if mode == "analytics":
                    if route != "/api/analytics/import":
                        return self.respond({"error": "not found"}, 404)
                    with workbench._lock:
                        with Workbench() as scratch:
                            trial = scratch.create(body["trade"])
                            payload = {k: v for k, v in body.items() if k != "trade"}
                            payload["trade_id"] = trial["trade_id"]
                            checked = scratch.csv(payload, commit=True)
                            if not checked["committed"] or not checked["counts"]["imported"]:
                                raise ValueError("CSV validation failed: " + str(checked["errors"]))
                        trade = workbench.create(body["trade"])
                        payload["trade_id"] = trade["trade_id"]
                        result = workbench.csv(payload, commit=True)
                elif route == "/api/journal/create":
                    result = workbench.create(body)
                elif route == "/api/journal/fill":
                    result = workbench.fill(body)
                elif route == "/api/journal/note":
                    result = workbench.note(body)
                elif route == "/api/journal/stop":
                    result = workbench.stop(body)
                elif route == "/api/journal/csv/preview":
                    result = workbench.csv(body)
                elif route == "/api/journal/csv/import":
                    result = workbench.csv(body, commit=True)
                elif route == "/api/replay/start":
                    result = workbench.start_replay(
                        body["session_id"], start=body.get("start"),
                        commission=body.get("commission"), fees=body.get("fees"))
                elif route == "/api/replay/resume":
                    result = workbench.resume_replay(body["attempt_id"])
                elif route == "/api/replay/action":
                    result = workbench.replay_action(body)
                else:
                    return self.respond({"error": "not found"}, 404)
                self.respond({"result": result})
            except (KeyError, TypeError, ValueError, LookupError) as exc:
                self.respond({"error": str(exc)}, 400)
            except Exception:
                # Do not expose CSV content or sensitive internal file paths.
                self.respond({"error": "internal error"}, 500)
    return Handler


def main(argv=None, *, mode="journal"):
    port = 8766 if mode == "journal" else 8767
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=port, choices=[port])
    p.add_argument("--data-dir", type=Path,
                   default=Path.home() / ".trade-alerts" / ("m06" if mode == "journal" else "m07"))
    p.add_argument("--demo", action="store_true", help="seed synthetic replay fixture")
    args = p.parse_args(argv)
    with Workbench(args.data_dir) as workbench:
        if mode == "journal" and args.demo and not workbench.replay_sessions():
            # Only test fixture data, never historical market/provider records.
            from examples.live_first_market_replay import populate
            populate(workbench.storage)
        with ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(workbench, mode=mode, port=port)) as server:
            print(f"Standalone {mode}: http://127.0.0.1:{args.port}", flush=True)
            server.serve_forever()


if __name__ == "__main__":
    main()
