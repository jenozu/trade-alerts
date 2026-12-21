"""Phase 3: M03 and M05 on the shared service. Offline: the rehearsal fixtures (real
ConnectionManager, fake REST and hub, 7 days of bars) with the clock held at the fixture."""
import json
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from src.live_contracts import TIMEFRAMES
from src.live_first_analysis import ContinuousAnalysis
from src.live_projectx import ConnectionManager
from tests.test_practice_rehearsal import FakeHub, FakeREST, MONDAY_10_ET, RehearsalTests
import unified.analysis_views  # noqa: F401  (patched by name below)
from unified.market_data import (ACTIVATION_PHRASE, PRACTICE_SETTINGS, MarketDataService,
                                 MarketDataUnavailable)

NOW = MONDAY_10_ET + timedelta(seconds=1)


class Pinned(datetime):
    now_value = NOW

    @classmethod
    def now(cls, tz=None):
        return cls.fromtimestamp(cls.now_value.timestamp(), tz or timezone.utc)


class HoleREST(FakeREST):
    def retrieve_bars(self, **kwargs):
        rows = super().retrieve_bars(**kwargs)
        return rows[:-200] + rows[-140:]


class AnalysisViewTests(unittest.TestCase):
    wait = RehearsalTests.wait

    def setUp(self):
        Pinned.now_value = NOW
        for name in ("src.live_first_runtime.datetime", "src.premarket_refresh_service.datetime",
                     "unified.analysis_views.datetime"):
            patcher = mock.patch(name, Pinned)
            patcher.start()
            self.addCleanup(patcher.stop)

    def serve(self, rest=None, events=5):
        self.hub = FakeHub(events)
        self.manager = ConnectionManager(rest or FakeREST(), hub_factory=lambda token: self.hub,
                                         clock=lambda: MONDAY_10_ET, **PRACTICE_SETTINGS)
        service = MarketDataService("projectx-practice", manager_factory=lambda: self.manager)
        self.addCleanup(service.close)
        service.activate(ACTIVATION_PHRASE)
        self.assertTrue(self.wait(lambda: self.hub.left == 0 and self.manager.store is not None, 20))
        return service

    def test_m03_reports_context_without_running_the_strategy(self):
        service = self.serve()
        with mock.patch.object(ContinuousAnalysis, "prepare", autospec=True,
                               side_effect=ContinuousAnalysis.prepare) as prepare:
            report = service.calculate("M03")
        self.assertEqual([c.kwargs.get("strategy") for c in prepare.call_args_list], [False])
        self.assertIsNotNone(report["sections"], report.get("reason"))
        self.assertEqual(report["premarket"]["scope"], "partial_independent_context")
        rows = report["sections"]["signed_snr"]["rows"]
        self.assertEqual({tf: rows[tf]["status"] for tf in TIMEFRAMES},
                         dict.fromkeys(TIMEFRAMES, "available"))
        slots = report["sections"]["session_levels"]["slots"]
        self.assertEqual(slots["pdh"]["status"], "final")
        self.assertEqual(report["sections"]["scenarios"], [])
        self.assertEqual(report["market_data"]["source"], "projectx-practice")
        self.assertNotIn("mnq-strategy", [t.name for t in threading.enumerate()])
        json.dumps(report, allow_nan=False)

    def test_m03_levels_match_m02(self):
        service = self.serve()
        slots = service.calculate("M03")["sections"]["session_levels"]["slots"]
        m02 = {x["label"]: x["zone"]["lower"] for x in service.calculate("M02")["levels"]}
        self.assertEqual({k: v["price"] for k, v in slots.items() if v["price"] is not None}, m02)

    def test_m03_fails_closed_once_the_trade_receipt_expires(self):
        service = self.serve()
        Pinned.now_value = NOW + timedelta(minutes=10)
        report = service.calculate("M03")
        self.assertIsNone(report["sections"])
        self.assertIn("unavailable", report["reason"])
        self.assertFalse(report["actionable"])

    def test_m03_and_m05_reject_an_unexplained_history_gap(self):
        service = self.serve(HoleREST())
        for module in ("M03", "M05"):
            with self.assertRaises(MarketDataUnavailable) as caught:
                service.calculate(module)
            self.assertEqual(str(caught.exception), "unclassified_history_gap")

    def test_m05_shows_context_and_withholds_setup_confirmation(self):
        context = self.serve().calculate("M05")
        self.assertEqual(context["state"], "SETUP CONFIRMATION UNAVAILABLE")
        self.assertIs(context["entry_eligible"], False)
        self.assertIs(context["entry_activation"], False)
        self.assertIs(context["context_current"], True)
        self.assertEqual(context["session"]["phase"], "rth")
        self.assertIs(context["session"]["in_manual_entry_window"], True)
        self.assertEqual(set(context["snr"]["completed"]), set(TIMEFRAMES))
        self.assertTrue(context["levels"])
        self.assertEqual([x["id"] for x in context["withheld"]], ["R1", "R2", "R3", "R4"])
        json.dumps(context, allow_nan=False)

    def test_nothing_is_reported_before_activation(self):
        service = MarketDataService("projectx-practice")
        for module in ("M03", "M05"):
            with self.assertRaises(MarketDataUnavailable) as caught:
                service.calculate(module)
            self.assertEqual(str(caught.exception), "prepared_not_activated")


class SyntheticTests(unittest.TestCase):
    def test_synthetic_m03_is_unchanged_and_m05_stays_a_replay(self):
        from standalone.tools import calculate
        service = MarketDataService("synthetic")
        self.assertEqual(service.calculate("M03"), calculate("M03"))
        with self.assertRaises(MarketDataUnavailable):
            service.calculate("M05")


if __name__ == "__main__":
    unittest.main()
