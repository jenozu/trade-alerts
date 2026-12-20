import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app_modular.context_levels import calculate_session_levels
from app_modular.server import DrawingRegistry, market_context

ET = ZoneInfo("America/New_York")


def fixture(start, end, missing=None):
    bars = []
    cursor = start.astimezone(timezone.utc)
    end = end.astimezone(timezone.utc)
    while cursor < end:
        if cursor != missing:
            bars.append({"time": cursor.isoformat(), "open": 100, "high": 101,
                         "low": 99, "close": 100, "contract": "SYNTH:MNQ:DEMO"})
        cursor += timedelta(minutes=1)
    return bars


class ContextLevelTests(unittest.TestCase):
    def test_completed_windows_have_actual_extrema(self):
        start = datetime(2026, 12, 17, 9, 30, tzinfo=ET)
        end = datetime(2026, 12, 18, 9, 30, tzinfo=ET)
        bars = fixture(start, end)
        levels = {x["label"]: x for x in calculate_session_levels(bars, end)}
        self.assertEqual(levels["PDH"]["status"], "completed")
        self.assertEqual(levels["PDH"]["price"], 101)
        self.assertEqual(levels["LOH"]["status"], "completed")
        self.assertEqual(levels["ONL"]["status"], "completed")
        self.assertEqual(levels["PMH"]["status"], "completed")

    def test_missing_minute_withholds_window_and_drawings(self):
        now = datetime(2026, 12, 18, 9, 30, tzinfo=ET)
        start = datetime(2026, 12, 17, 9, 30, tzinfo=ET)
        missing = datetime(2026, 12, 18, 4, 1, tzinfo=ET).astimezone(timezone.utc)
        levels = calculate_session_levels(fixture(start, now, missing), now)
        mapped = {x["label"]: x for x in levels}
        self.assertIsNone(mapped["PMH"]["price"])
        self.assertEqual(mapped["PMH"]["status"], "unavailable")
        drawings = DrawingRegistry()
        drawings.sync(levels)
        self.assertNotIn("PMH", {x["label"] for x in drawings.list()})

    def test_future_candles_cannot_change_current_extrema(self):
        now = datetime(2026, 12, 18, 4, 30, tzinfo=ET)
        start = datetime(2026, 12, 17, 18, tzinfo=ET)
        bars = fixture(start, now)
        first = calculate_session_levels(bars, now)
        bars.append({"time": (now + timedelta(minutes=10)).isoformat(),
                     "open": 100, "high": 999, "low": 1, "close": 100})
        self.assertEqual(first, calculate_session_levels(bars, now))

    def test_wrong_contract_is_rejected(self):
        now = datetime(2026, 12, 18, 9, 30, tzinfo=ET)
        bars = fixture(now-timedelta(minutes=1), now)
        bars[0]["contract"] = "NQ"
        with self.assertRaises(ValueError):
            calculate_session_levels(bars, now)

    def test_no_structural_levels_are_invented(self):
        context = market_context()
        self.assertEqual(context["structural_levels"], [])
        self.assertTrue(all(x["status"] != "validated" for x in context["levels"]))


if __name__ == "__main__":
    unittest.main()
