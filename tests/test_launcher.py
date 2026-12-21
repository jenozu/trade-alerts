"""Launcher reliability: exclusive ports, stale-instance detection, activation gate."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from tests import test_practice_rehearsal
from tests.test_phase3_analysis_views import Pinned
from unified import launch, practice_check
from unified.build_info import build_info
from unified.market_data import ACTIVATION_PHRASE, MarketDataService
from unified.server import UnifiedServer, open_workbench, serve

ROOT = Path(__file__).resolve().parents[1]


class OldServer(BaseHTTPRequestHandler):
    """Health response of the pre-version build that was mistaken for a new one."""
    def do_GET(self):
        body = json.dumps(dict(service="trade-alerts-unified", mode="synthetic")).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class LauncherTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.addCleanup(setattr, launch, "LOG", launch.LOG)
        launch.LOG = self.dir / "launcher.log"

    def background(self, server):
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(5)))
        return server.server_address[1]

    def app(self, market=None, name="journal"):
        """Real app on a free port."""
        workbench = open_workbench(self.dir / name)
        server = UnifiedServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        started = threading.Event()
        thread = threading.Thread(target=serve, daemon=True, args=(
            server, workbench, market or MarketDataService(), self.dir / name,
            lambda _: started.set()))
        thread.start()
        self.assertTrue(started.wait(20))
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(5),
                                 workbench.close()))
        return server.server_address[1]

    def quiet(self, function, *args, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = function(*args, **kwargs)
        return result, out.getvalue()

    def test_port_cannot_be_shared_in_either_direction(self):
        old = self.background(ThreadingHTTPServer(("127.0.0.1", 0), OldServer))
        with self.assertRaises(OSError):
            UnifiedServer(("127.0.0.1", old), BaseHTTPRequestHandler)
        new = self.app()
        for kind in (UnifiedServer, ThreadingHTTPServer):
            with self.assertRaises(OSError):
                kind(("127.0.0.1", new), OldServer)

    def test_older_instance_is_named_and_skipped(self):
        port = self.background(ThreadingHTTPServer(("127.0.0.1", 0), OldServer))
        (server, running), text = self.quiet(launch.acquire_port, port, "synthetic", self.dir)
        self.addCleanup(server.server_close)
        self.assertIsNone(running)
        self.assertNotEqual(server.server_address[1], port)
        self.assertIn("OLDER version", text)
        if os.name == "nt":
            self.assertIn(f"process {os.getpid()}", text)

    def test_only_identical_instance_is_reused(self):
        port = self.app()
        found = launch.health(port)
        self.assertEqual(found["build"], build_info())
        self.assertFalse(found["orders_enabled"])
        self.assertEqual(launch.acquire_port(port, "synthetic", self.dir / "journal"), (None, port))
        self.assertFalse(launch.is_current(found, "projectx-practice", self.dir / "journal"))
        self.assertFalse(launch.is_current(found, "synthetic", self.dir / "other"))
        changed = dict(found, build=dict(found["build"], fingerprint="different"))
        self.assertFalse(launch.is_current(changed, "synthetic", self.dir / "journal"))

    def test_journal_holder_on_a_higher_port_is_found(self):
        port = self.app()
        args = ["--no-browser", "--port", str(port - 1), "--data-dir", str(self.dir / "journal")]
        code, text = self.quiet(launch.main, args)
        self.assertEqual(code, 0, text)
        self.assertIn(f"already running at http://127.0.0.1:{port}", text)
        code, text = self.quiet(launch.main, args + ["--source", "projectx-practice"])
        self.assertEqual(code, 4, text)
        self.assertIn(f"port {port}", text)

    def test_launcher_process_stays_up_and_explains_conflicts(self):
        env = dict(os.environ, USERPROFILE=str(self.dir), HOME=str(self.dir))
        port = UnifiedServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        number = port.server_address[1]
        port.server_close()
        base = [sys.executable, "-m", "unified.launch", "--no-browser", "--port", str(number)]
        proc = subprocess.Popen(base, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 30
            while not launch.health(number, 1) and time.monotonic() < deadline:
                self.assertIsNone(proc.poll(), "launcher exited early")
                time.sleep(.2)
            again, other = (subprocess.run(base + extra, cwd=ROOT, env=env, text=True,
                                           stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
                            for extra in ([], ["--source", "projectx-practice"]))
            self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
            self.assertIn("already running", again.stdout)
            self.assertEqual(other.returncode, 4, other.stdout + other.stderr)
            self.assertIn("Close that window", other.stdout)
            self.assertIsNone(proc.poll(), "first launcher must be left running")
            log = (self.dir / ".trade-alerts/logs/launcher.log").read_text(encoding="utf-8")
            self.assertIn("ready http://", log)
            self.assertIn("journal in use", log)
        finally:
            proc.kill()
            proc.wait(10)
            # A Windows venv python.exe is a stub; its child exits slightly later.
            database = self.dir / ".trade-alerts/unified/sessions.sqlite3"
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                try:
                    database.unlink(missing_ok=True)
                    break
                except PermissionError:
                    time.sleep(.1)

    def test_activation_needs_typed_phrase_at_a_keyboard(self):
        made = []
        market = MarketDataService("projectx-practice", manager_factory=lambda: made.append(1))

        def eof(_):
            raise EOFError
        for ask, interactive in ((lambda _: "", True), (lambda _: "yes", True),
                                 (lambda _: ACTIVATION_PHRASE.lower(), True), (eof, True),
                                 (lambda _: ACTIVATION_PHRASE, False)):
            result, _ = self.quiet(launch.request_activation, market, ask=ask, interactive=interactive)
            self.assertFalse(result)
        self.assertEqual(made, [])
        self.assertFalse(market.status()["provider_activated"])

    def test_practice_check_end_to_end_with_fake_provider(self):
        report = self.dir / "report.json"
        idle = self.app(MarketDataService("projectx-practice"), "idle")
        result, _ = self.quiet(practice_check.run, f"http://127.0.0.1:{idle}", timeout=5, report=report)
        self.assertFalse(result)
        self.assertFalse(report.exists())
        rehearsal = test_practice_rehearsal.RehearsalTests()
        self.addCleanup(rehearsal.doCleanups)
        port = self.app(rehearsal.start(5), "practice")
        # M03 checks its trade-receipt deadline against the clock: hold it at the fixture.
        for name in ("src.live_first_runtime.datetime", "src.premarket_refresh_service.datetime",
                     "unified.analysis_views.datetime"):
            patcher = mock.patch(name, Pinned)
            patcher.start()
            self.addCleanup(patcher.stop)
        result, text = self.quiet(practice_check.run, f"http://127.0.0.1:{port}", timeout=60, report=report)
        self.assertTrue(result, text)
        saved = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual(set(saved["checks"]), {"feed", "safety", "M01", "M02", "M03", "M04", "M05"})


if __name__ == "__main__":
    unittest.main()
