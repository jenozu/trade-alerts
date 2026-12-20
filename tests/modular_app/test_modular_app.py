import json
import threading
import unittest
from http.client import HTTPConnection
from app_modular.server import AppState, aggregate, direction, signed_snr, synthetic_bars


class ModularAppTests(unittest.TestCase):
    def test_signed_snr_requires_period_plus_anchor(self):
        self.assertIsNone(signed_snr(synthetic_bars(14)))
        self.assertIsNotNone(signed_snr(synthetic_bars(15)))

    def test_thresholds_are_strict_and_neutral_is_inclusive(self):
        self.assertEqual(direction(1.25), "neutral")
        self.assertEqual(direction(-1.25), "neutral")
        self.assertEqual(direction(1.250001), "bullish")
        self.assertEqual(direction(-1.250001), "bearish")

    def test_all_seven_module_payloads_are_present(self):
        state = AppState().snapshot()
        for key in ("snr", "context", "premarket", "drawings", "monitor", "journal", "analytics"):
            self.assertIn(key, state)
        self.assertEqual([x["timeframe"] for x in state["snr"]["readings"]], ["1m", "5m", "15m", "30m", "1h", "4h"])
        self.assertFalse(state["health"]["orders_enabled"])
        self.assertFalse(state["health"]["provider_enabled"])

    def test_drawing_clear_only_removes_owned_registry(self):
        app = AppState()
        app.drawings.sync(app.snapshot()["context"]["levels"])
        self.assertTrue(app.drawings.list())
        self.assertTrue(all(x["owner"] == "assistant" for x in app.drawings.list()))
        app.drawings.clear()
        self.assertEqual(app.drawings.list(), [])

    def test_practice_journal_is_separate_and_unknown_pnl_stays_unknown(self):
        app = AppState()
        app.journal.append({"id": "practice-1", "category": "hypothetical", "status": "open", "pnl": None})
        self.assertEqual(app.snapshot()["analytics"]["sample_size"], 0)
        self.assertEqual(app.snapshot()["analytics"]["known_pnl"], 0)


if __name__ == "__main__":
    unittest.main()
