"""Offline rehearsal of the ProjectX practice path: the REAL ConnectionManager and
MarketDataService with a fake REST client, hub and clock. No network or credentials."""
import time
import unittest
from datetime import datetime, timedelta, timezone

from src.live_contracts import is_scheduled_trading_minute
from src.live_projectx import ConnectionManager, iso
from unified.market_data import ACTIVATION_PHRASE, PRACTICE_SETTINGS, MarketDataService

CID = "CON.F.US.MNQ.Z26"
MINUTE = timedelta(minutes=1)
MONDAY_10_ET = datetime(2026, 12, 14, 15, 0, 5, tzinfo=timezone.utc)


class FakeREST:
    def search_contracts(self, *, search_text):
        return [dict(id=CID, name="MNQZ26", symbolId="F.US.MNQ", activeContract=True,
                     tickSize=.25, tickValue=.5)]

    def retrieve_bars(self, *, contract_id, start_time, end_time):
        rows, t = [], start_time
        while t < end_time:
            if is_scheduled_trading_minute(t):
                base = 20000 + (int(t.timestamp()) // 60 % 97) * .25
                rows.append(dict(t=iso(t), o=base, h=base + 2, l=base - 2, c=base + .5, v=10))
            t += MINUTE
        return rows

    def authenticate(self, *, force=False):
        return "fake-token"

    def invalidate(self):
        pass


class FakeHub:
    """Backlog of trades, delivered one per poll like the real MarketHub."""
    def __init__(self, count):
        self.left = count

    def subscribe(self, contract_id):
        pass

    def poll(self):
        if not self.left:
            time.sleep(.01)
            return None
        self.left -= 1
        t = MONDAY_10_ET - timedelta(seconds=2) + timedelta(milliseconds=self.left % 1000)
        return "GatewayTrade", [CID, dict(symbolId="F.US.MNQ", timestamp=iso(t),
                                          price=20000.0, volume=1, type=0)], MONDAY_10_ET

    def close(self):
        pass


class RehearsalTests(unittest.TestCase):
    def start(self, events=500):
        self.hub = FakeHub(events)
        self.manager = ConnectionManager(FakeREST(), hub_factory=lambda token: self.hub,
                                         clock=lambda: MONDAY_10_ET, **PRACTICE_SETTINGS)
        service = MarketDataService("projectx-practice", manager_factory=lambda: self.manager)
        self.addCleanup(service.close)
        service.activate(ACTIVATION_PHRASE)
        return service

    def wait(self, condition, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if condition():
                return True
            time.sleep(.05)
        return False

    def test_busy_stream_is_drained(self):
        self.start(500)
        self.assertTrue(self.wait(lambda: self.hub.left == 0, 20),
                        f"{self.hub.left} of 500 events still queued")

    def test_monday_session_is_fresh_for_all_three_modules(self):
        service = self.start(5)
        self.assertTrue(self.wait(lambda: self.hub.left == 0, 20))
        m01, m02, m04 = (service.calculate(m) for m in ("M01", "M02", "M04"))
        self.assertEqual({tf: r["value"] is not None for tf, r in m01["completed"].items()},
                         dict.fromkeys(("1m", "5m", "15m", "30m", "1h", "4h"), True))
        self.assertTrue(m02["fresh"], "scheduled halts/weekend must not degrade the feed")
        self.assertEqual(m02["readiness"]["previous_day"]["status"], "final")
        self.assertTrue(m04["fresh"])
        self.assertEqual(service.status()["reason"], "streaming")

    def test_unscheduled_gap_still_degrades(self):
        real = FakeREST.retrieve_bars
        hole = (MONDAY_10_ET - timedelta(minutes=40), MONDAY_10_ET - timedelta(minutes=30))
        def holed(rest, **kw):
            return [r for r in real(rest, **kw)
                    if not hole[0] <= datetime.fromisoformat(r["t"]) < hole[1]]
        FakeREST.retrieve_bars = holed
        self.addCleanup(setattr, FakeREST, "retrieve_bars", real)
        service = self.start(5)
        self.assertTrue(self.wait(lambda: self.hub.left == 0, 20))
        with self.assertRaisesRegex(RuntimeError, "unclassified_history_gap"):
            service.calculate("M02")


if __name__ == "__main__":
    unittest.main()
