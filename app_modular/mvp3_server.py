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

PAGE = Path(__file__).resolve().parent / "static" / "mvp3.html"
PORT = 8766
MAX_BODY = 1_200_000


def handler_for(workbench):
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
                f"127.0.0.1:{PORT}", f"localhost:{PORT}"
            )

        def _write_allowed(self):
            origin = self.headers.get("Origin")
            return self._local() and origin in (
                None, f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"
            )

        def do_GET(self):
            if not self._local():
                return self.respond({"error": "loopback host required"}, 403)
            route = urlsplit(self.path)
            try:
                if route.path in ("/", "/index.html"):
                    raw = PAGE.read_bytes()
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
                elif route.path == "/api/replay/sessions":
                    self.respond({"sessions": workbench.replay_sessions()})
                elif route.path == "/api/replay/view":
                    self.respond({"replay": workbench._practice_view()})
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
                if route == "/api/journal/create":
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


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=PORT, choices=[PORT])
    p.add_argument("--data-dir", type=Path,
                   default=Path.home() / ".trade-alerts" / "mvp3")
    p.add_argument("--demo", action="store_true", help="seed synthetic replay fixture")
    args = p.parse_args(argv)
    with Workbench(args.data_dir) as workbench:
        if args.demo and not workbench.replay_sessions():
            # Only test fixture data, never historical market/provider records.
            from examples.live_first_market_replay import populate
            populate(workbench.storage)
        with ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(workbench)) as server:
            print(f"MVP3 synthetic workbench: http://127.0.0.1:{args.port}", flush=True)
            server.serve_forever()


if __name__ == "__main__":
    main()
