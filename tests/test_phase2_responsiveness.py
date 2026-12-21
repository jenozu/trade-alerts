"""Phase 2 request latency, shared locking and HTTP disconnects. Offline: the REAL
ConnectionManager and server with a fake provider."""
import copy
import http.client
import json
import os
import socket
import struct
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from src import live_projectx
from src.live_projectx import ConnectionManager
from standalone_mvp3.mvp3 import Workbench
from tests.test_practice_rehearsal import FakeHub, FakeREST, MONDAY_10_ET
from unified.market_data import (ACTIVATION_PHRASE, PRACTICE_SETTINGS, MarketDataService,
                                 MarketDataUnavailable)
from unified.practice_check import evaluate
from unified.server import UnifiedServer, handler_for_unified


def wait(condition, seconds=20):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        time.sleep(.02)
    return condition()


class BlockingHub(FakeHub):
    """After its backlog, poll() blocks like a quiet websocket recv()."""
    def __init__(self):
        super().__init__(3)
        self.block, self.blocked, self.release = False, threading.Event(), threading.Event()

    def poll(self):
        if self.block:
            self.blocked.set()
            self.release.wait(30)
        return super().poll()


class BlockingREST(FakeREST):
    """The history reconcile blocks like a slow or rate-limited provider."""
    def __init__(self):
        self.block, self.blocked, self.release = False, threading.Event(), threading.Event()

    def retrieve_bars(self, **kw):
        if self.block:
            self.blocked.set()
            self.release.wait(30)
        return super().retrieve_bars(**kw)


def start(test, rest=None, hub=None):
    rest, hub = rest or BlockingREST(), hub or BlockingHub()
    manager = ConnectionManager(rest, hub_factory=lambda token: hub,
                                clock=lambda: MONDAY_10_ET, **PRACTICE_SETTINGS)
    service = MarketDataService("projectx-practice", manager_factory=lambda: manager)

    def stop():
        rest.release.set()
        hub.release.set()
        service.close()
    test.addCleanup(stop)
    service.activate(ACTIVATION_PHRASE)
    test.assertTrue(wait(lambda: hub.left == 0 and manager.connection == "connected"))
    return service, manager, rest, hub


def within(test, seconds, call):
    """Run call() in a thread; fail rather than hang if it cannot finish."""
    out = []
    def run():
        try:
            out.append((True, call()))
        except Exception as exc:
            out.append((False, exc))
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(seconds)
    test.assertFalse(thread.is_alive(), f"still blocked after {seconds}s")
    ok, value = out[0]
    if not ok:
        raise value
    return value


class LockingTests(unittest.TestCase):
    def test_request_does_not_wait_for_a_blocked_websocket_read(self):
        service, _, _, hub = start(self)
        hub.block = True
        self.assertTrue(hub.blocked.wait(10))
        result = within(self, 15, lambda: service.calculate("M02"))
        self.assertTrue(result["fresh"])

    def test_request_does_not_wait_for_a_blocked_history_fetch(self):
        service, manager, rest, _ = start(self)
        rest.block = True
        manager.next_reconcile = 0
        self.assertTrue(rest.blocked.wait(10))
        self.assertTrue(within(self, 15, lambda: service.calculate("M02"))["fresh"])


class ValidationCostTests(unittest.TestCase):
    def test_unchanged_bars_are_not_revalidated_by_the_store(self):
        service, manager, _, _ = start(self)
        service.calculate("M02")
        real, calls = live_projectx.validate_candle, []
        with mock.patch.object(live_projectx, "validate_candle",
                               lambda *a: (calls.append(1), real(*a))[1]):
            service.calculate("M02")
        self.assertLess(len(calls), 100, "the store revalidated unchanged completed bars")

    def test_a_changed_stored_bar_is_still_rejected(self):
        service, manager, _, _ = start(self)
        service.calculate("M02")
        with manager.lock:
            key = sorted(manager.store.bars)[100]
            manager.store.bars[key]["high"] = manager.store.bars[key]["low"] - 1
        with self.assertRaises(ValueError):
            service.calculate("M02")

    def test_consumers_cannot_alter_the_stored_bars(self):
        service, manager, _, _ = start(self)
        payload, _ = service.inputs("M02")
        payload["candles"][0]["instrument"]["symbol"] = "XXX"
        payload["candles"][0]["high"] = 0
        self.assertTrue(service.calculate("M02")["fresh"])

    def test_level_modules_do_not_build_snr_timeframes_but_keep_the_gap_rule(self):
        service, _, _, _ = start(self)
        with mock.patch("src.live_first_runtime.aggregate",
                        side_effect=AssertionError("M01 aggregation")):
            self.assertTrue(service.calculate("M02")["fresh"])
            self.assertTrue(service.calculate("M04")["fresh"])
        with mock.patch.object(service, "_view") as view:
            bad = service_view = copy.deepcopy(MarketDataService._view(service))
            del service_view["completed"][-200:-190]
            view.return_value = bad
            for module in ("M01", "M02", "M04"):
                with self.assertRaisesRegex(MarketDataUnavailable, "unclassified_history_gap"):
                    service.calculate(module)


class CoalescingTests(unittest.TestCase):
    def test_overlapping_requests_share_work_and_never_get_older_data(self):
        service = MarketDataService("synthetic")
        started, release, runs = threading.Event(), threading.Event(), []

        def slow(module):
            runs.append(module)
            number = len(runs)
            started.set()
            release.wait(10)
            return {"run": number, "nested": []}

        results = []
        with mock.patch.object(service, "_compute", slow):
            def call():
                results.append(service.calculate("M02"))
            first = threading.Thread(target=call)
            first.start()
            self.assertTrue(started.wait(5))
            later = [threading.Thread(target=call) for _ in range(5)]
            for t in later:
                t.start()
            time.sleep(.3)
            release.set()
            for t in [first, *later]:
                t.join(10)
        self.assertEqual(len(runs), 2, "five waiting requests must share one new run")
        # Requests made during run 1 must not receive run 1's older snapshot.
        self.assertEqual(sorted(r["run"] for r in results), [1, 2, 2, 2, 2, 2])
        self.assertEqual(len({id(r["nested"]) for r in results}), 6, "detached copies")

    def test_a_failure_is_shared_but_not_remembered(self):
        service = MarketDataService("synthetic")
        with mock.patch.object(service, "_compute",
                               side_effect=MarketDataUnavailable("unclassified_history_gap")):
            with self.assertRaises(MarketDataUnavailable):
                service.calculate("M02")
        self.assertIn("levels", service.calculate("M02"))


class DisconnectTests(unittest.TestCase):
    def serve(self, market):
        data = tempfile.TemporaryDirectory()
        workbench = Workbench(data.name)
        server = UnifiedServer(("127.0.0.1", 0), None)
        port = server.server_address[1]
        server.RequestHandlerClass = handler_for_unified(workbench, port=port, market=market)
        errors, finished = [], threading.Event()
        server.handle_error = lambda *a: errors.append(a)
        real = server.process_request_thread
        server.process_request_thread = lambda *a: (real(*a), finished.set())
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def stop():
            server.shutdown()
            server.server_close()
            workbench.close()
            data.cleanup()
        self.addCleanup(stop)
        return port, errors, finished

    def abandon(self, port, request, ready, release, finished):
        sock = socket.create_connection(("127.0.0.1", port))
        sock.sendall(request)
        self.assertTrue(ready.wait(5))
        linger = "hh" if os.name == "nt" else "ii"  # struct linger differs by platform
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack(linger, 1, 0))
        sock.close()  # abortive, like a browser tab leaving the page
        time.sleep(.2)
        release.set()
        self.assertTrue(finished.wait(10))

    def test_closed_client_gets_one_attempt_and_no_traceback(self):
        ready, release = threading.Event(), threading.Event()
        market = MarketDataService("synthetic")
        real = market.calculate

        def slow(module):
            ready.set()
            release.wait(10)
            return real(module)
        market.calculate = slow
        port, errors, finished = self.serve(market)
        attempts = []
        real_dumps = json.dumps
        counting = SimpleNamespace(
            loads=json.loads, dumps=lambda *a, **k: (attempts.append(a[0]), real_dumps(*a, **k))[1])
        with mock.patch("unified.server.json", counting):
            self.abandon(port, (
                f"POST /modules/M02/calculate HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                "Content-Type: application/json\r\nContent-Length: 4\r\n\r\nnull").encode(),
                ready, release, finished)
        self.assertEqual(errors, [])
        self.assertEqual(len(attempts), 1, "no second (500) response after a disconnect")
        # The server still answers the next client.
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        connection.request("GET", "/api/health")
        self.assertEqual(connection.getresponse().status, 200)
        connection.close()

    def test_closed_client_on_journal_route_is_quiet(self):
        ready, release = threading.Event(), threading.Event()
        from standalone_mvp3 import mvp3
        real = mvp3.Workbench.state

        def slow(self_, **kw):
            ready.set()
            release.wait(10)
            return real(self_, **kw)
        with mock.patch.object(mvp3.Workbench, "state", slow):
            port, errors, finished = self.serve(MarketDataService("synthetic"))
            self.abandon(port, (f"GET /modules/M06/api/state HTTP/1.1\r\n"
                                f"Host: 127.0.0.1:{port}\r\n\r\n").encode(),
                         ready, release, finished)
        self.assertEqual(errors, [])


class PracticeCheckTests(unittest.TestCase):
    STATUS = dict(connection="connected", reason="streaming", orders_enabled=False, read_only=True)

    def m02(self, **readiness):
        body = dict(market_data=dict(source="projectx-practice"), fresh=True,
                    readiness={k: dict(status=s, reason=r) for k, (s, r) in readiness.items()})
        return evaluate(self.STATUS, {"M02": (200, body)})["M02"]

    def test_missing_history_fails_the_m02_check(self):
        ok, detail = self.m02(london=("unavailable", "missing_completed_minutes"),
                              premarket=("final", None))
        self.assertFalse(ok)
        self.assertIn("london=missing_completed_minutes", detail)

    def test_policy_and_not_yet_started_windows_are_reported_not_failed(self):
        ok, detail = self.m02(previous_day=("unavailable", "approved_closure_intersects_window"),
                              premarket=("unavailable", "not_started_or_no_completed_minute"),
                              london=("developing", None))
        self.assertTrue(ok, detail)
        self.assertIn("previous_day=approved_closure_intersects_window", detail)

    def test_no_levels_at_all_fails(self):
        self.assertFalse(self.m02()[0])


if __name__ == "__main__":
    unittest.main()
