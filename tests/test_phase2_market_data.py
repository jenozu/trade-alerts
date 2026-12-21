"""Phase 2: shared read-only market-data service for M01/M02/M04 (no network)."""
import http.client
import json
import tempfile
import threading
import unittest
from copy import deepcopy
from datetime import timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

from standalone.tools import calculate
from standalone_mvp3.mvp3 import Workbench
from unified.market_data import (ACTIVATION_PHRASE, MarketDataService,
                                 MarketDataUnavailable, inputs_from_view)
from unified.server import handler_for_unified
from tests.test_independent_chart_levels import minutes, fresh, et, INST

ROOT = Path(__file__).resolve().parents[1]


def practice_view(cutoff="2026-12-14T09:30"):
    """ProjectX ConnectionManager.view()-shaped bundle, including a weekend closure."""
    rows = minutes("2026-12-11T09:30", "2026-12-11T17:00") + minutes("2026-12-13T18:00", cutoff)
    return dict(generation=1, as_of_utc=et(cutoff).isoformat(), instrument=deepcopy(INST),
                feed=fresh(cutoff, rows), completed=rows, provisional=None, snr_seed=None)


class FakeManager:
    def __init__(self, view):
        self._view, self.steps, self.closed = view, 0, False

    def step(self):
        self.steps += 1

    def view(self):
        return deepcopy(self._view)

    def diagnostics(self):
        return dict(connection="connected", completed_count=len(self._view["completed"]))

    def close(self):
        self.closed = True


def strip(result):
    result = dict(result)
    result.pop("market_data", None)
    return result


class ServiceTests(unittest.TestCase):
    def test_synthetic_matches_accepted_standalone_results(self):
        service = MarketDataService()
        for module in ("M01", "M02", "M04"):
            with self.subTest(module=module):
                shared = service.calculate(module)
                self.assertEqual(shared["market_data"]["source"], "synthetic")
                self.assertEqual(json.dumps(strip(shared), sort_keys=True),
                                 json.dumps(calculate(module, None), sort_keys=True))

    def test_consumers_receive_detached_copies(self):
        service = MarketDataService()
        first, _ = service.inputs("M02")
        first["candles"].clear()
        second, _ = service.inputs("M02")
        self.assertTrue(second["candles"])
        with self.assertRaises(ValueError):
            service.inputs("M06")

    def test_practice_prepared_but_not_activated(self):
        made = []
        service = MarketDataService("projectx-practice",
                                    manager_factory=lambda: made.append(1))
        status = service.status()
        self.assertFalse(status["provider_activated"])
        self.assertFalse(status["orders_enabled"])
        self.assertEqual(status["reason"], "prepared_not_activated")
        with self.assertRaises(MarketDataUnavailable):
            service.calculate("M01")
        with self.assertRaises(MarketDataUnavailable):
            service.activate("yes")
        self.assertEqual(made, [], "provider must not be constructed without the phrase")
        with self.assertRaises(MarketDataUnavailable):
            MarketDataService().activate(ACTIVATION_PHRASE)

    def test_practice_view_drives_both_engines(self):
        fake = FakeManager(practice_view())
        service = MarketDataService("projectx-practice", manager_factory=lambda: fake,
                                    step_interval=0.01)
        service.activate(ACTIVATION_PHRASE)
        try:
            m01 = service.calculate("M01")
            m02 = service.calculate("M02")
            m04 = service.calculate("M04")
        finally:
            service.close()
        self.assertTrue(fake.closed)
        self.assertGreater(fake.steps, 0)
        self.assertEqual(set(m01["completed"]), {"1m", "5m", "15m", "30m", "1h", "4h"})
        self.assertIn("alignment", m01)
        self.assertEqual(m01["market_data"]["as_of_utc"], m02["market_data"]["as_of_utc"])
        self.assertTrue(m02["fresh"])
        self.assertIn("drawings", m04)
        self.assertEqual(m02["market_data"]["source"], "projectx-practice")

    def test_unscheduled_gap_is_refused(self):
        view = practice_view()
        del view["completed"][100:160]  # gap during a scheduled Friday session
        with self.assertRaises(MarketDataUnavailable):
            inputs_from_view(view, {})

    def test_practice_path_imports_outside_pytest_pythonpath(self):
        """Regression: launcher runs without pytest's pythonpath=src."""
        import os, subprocess, sys
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        code = ("import unified.market_data as m;"
                "from src.live_first_runtime import aggregate;print('ok')")
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env,
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.stdout.strip(), "ok", out.stderr[-500:])

    def test_no_order_capability_in_service(self):
        text = (ROOT / "unified" / "market_data.py").read_text().lower()
        for word in ("placeorder", "/api/order", "cancelorder", "modifyorder"):
            self.assertNotIn(word, text)


class ServerTests(unittest.TestCase):
    def serve(self, market):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        workbench = Workbench(tmp.name)
        self.addCleanup(workbench.close)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for_unified(workbench, port=0))
        port = server.server_address[1]
        server.RequestHandlerClass = handler_for_unified(workbench, port=port, market=market)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(5)))
        return port

    def call(self, port, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        headers = {"Host": f"127.0.0.1:{port}"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            c.request("POST" if body is not None else "GET", path,
                      body=body.encode() if body is not None else None, headers=headers)
            r = c.getresponse()
            return r.status, json.loads(r.read())
        finally:
            c.close()

    def test_synthetic_server_routes_through_shared_service(self):
        port = self.serve(MarketDataService())
        code, health = self.call(port, "/api/health")
        self.assertEqual((code, health["mode"], health["orders_enabled"]), (200, "synthetic", False))
        code, status = self.call(port, "/api/market-data/status")
        self.assertEqual(status["consumers"], ["M01", "M02", "M03", "M04", "M05"])
        for module in ("M01", "M02", "M04"):
            code, result = self.call(port, f"/modules/{module}/calculate", "null")
            self.assertEqual(code, 200, result)
            self.assertEqual(result["market_data"]["source"], "synthetic")
        code, result = self.call(port, "/modules/M03/calculate", "null")
        self.assertEqual(code, 200)
        self.assertNotIn("market_data", result)

    def test_practice_server_reports_503_until_activated(self):
        port = self.serve(MarketDataService("projectx-practice"))
        code, health = self.call(port, "/api/health")
        self.assertTrue(health["provider_enabled"])
        self.assertFalse(health["provider_activated"])
        code, result = self.call(port, "/modules/M01/calculate", "null")
        self.assertEqual((code, result["reason"]), (503, "prepared_not_activated"))
        # M03 and M05 use the same source: no silent synthetic substitution.
        code, result = self.call(port, "/modules/M03/calculate", "null")
        self.assertEqual((code, result["reason"]), (503, "prepared_not_activated"))
        code, result = self.call(port, "/modules/M05/context")
        self.assertEqual((code, result["reason"]), (503, "prepared_not_activated"))
        # Manual explicit JSON input still works without the provider.
        code, _ = self.call(port, "/modules/M03/calculate", "{}")
        self.assertEqual(code, 200)


if __name__ == "__main__":
    unittest.main()
