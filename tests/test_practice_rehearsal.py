"""Offline rehearsal of the ProjectX practice path: the REAL ConnectionManager and
MarketDataService with a fake REST client, hub and clock. No network or credentials."""
import os
import sys
import time
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone

from src.live_contracts import is_scheduled_trading_minute
from src.live_projectx import ConnectionManager, iso
from unified.market_data import (_practice_manager, ACTIVATION_PHRASE, HOLIDAY_APPROVAL_PHRASE, PRACTICE_SETTINGS,
                                 MarketDataService, MarketDataUnavailable, holiday_intervals)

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


H27 = "CON.F.US.MNQ.H27"
CLOSED = [(a, b) for _, a, b in holiday_intervals()]


def et_10(month, day, year=2026):
    return datetime(year, month, day, 15, 0, 5, tzinfo=timezone.utc)


class HolidayREST(FakeREST):
    """Returns no bars inside the Christmas and New Year closures, like the exchange."""
    def __init__(self, contract=H27, drop=()):
        self.contract, self.drop = contract, drop

    def search_contracts(self, *, search_text):
        return [dict(id=self.contract, name="MNQ" + self.contract[-3:], symbolId="F.US.MNQ",
                     activeContract=True, tickSize=.25, tickValue=.5)]

    def retrieve_bars(self, **kw):
        closed = [*CLOSED, *self.drop]
        return [r for r in super().retrieve_bars(**kw)
                if not any(a <= datetime.fromisoformat(r["t"]) < b for a, b in closed)]


class HolidayHub(FakeHub):
    def __init__(self, contract, now):
        self.left, self.contract, self.now = 3, contract, now

    def poll(self):
        if not self.left:
            time.sleep(.01)
            return None
        self.left -= 1
        t = self.now - timedelta(seconds=2) + timedelta(milliseconds=self.left)
        return "GatewayTrade", [self.contract, dict(symbolId="F.US.MNQ", timestamp=iso(t),
                                                    price=20000.0, volume=1, type=0)], self.now


class HolidayClosureTests(unittest.TestCase):
    def start(self, now, *, approve=True, contract=H27, drop=()):
        hub = HolidayHub(contract, now)
        manager = ConnectionManager(HolidayREST(contract, drop), hub_factory=lambda token: hub,
                                    clock=lambda: now, **PRACTICE_SETTINGS)
        service = MarketDataService("projectx-practice", manager_factory=lambda: manager)
        self.addCleanup(service.close)
        if approve:
            service.approve_holidays(HOLIDAY_APPROVAL_PHRASE, approved_on=now.date())
        service.activate(ACTIVATION_PHRASE)
        deadline = time.monotonic() + 30
        while hub.left and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertEqual(hub.left, 0)
        return service

    def assert_all_snr(self, m01):
        self.assertEqual([tf for tf, r in m01["completed"].items() if r["value"] is None], [])

    def refused(self, service):
        for module in ("M01", "M02", "M04"):
            with self.assertRaisesRegex(MarketDataUnavailable, "unclassified_history_gap"):
                service.calculate(module)

    def test_after_christmas_shortened_session_levels_stay_unavailable(self):
        service = self.start(et_10(12, 28))
        m01, m02, m04 = (service.calculate(m) for m in ("M01", "M02", "M04"))
        self.assert_all_snr(m01)
        self.assertTrue(m02["fresh"])
        self.assertTrue(m04["fresh"] and m04["drawings"])
        # Previous RTH is the shortened Dec 24 session: existing policy withholds it.
        self.assertEqual(m02["readiness"]["previous_day"]["reason"],
                         "approved_closure_intersects_window")

    def test_after_new_year_is_complete(self):
        service = self.start(et_10(1, 4, 2027))
        m01, m02 = service.calculate("M01"), service.calculate("M02")
        self.assert_all_snr(m01)
        self.assertTrue(m02["fresh"])
        self.assertEqual(m02["readiness"]["previous_day"]["status"], "final")

    def test_without_approval_the_closure_is_refused(self):
        self.refused(self.start(et_10(12, 28), approve=False))

    def test_approval_is_bound_to_the_exact_contract(self):
        self.refused(self.start(et_10(12, 28), contract="CON.F.US.MNQ.M27"))

    def test_missing_minutes_beside_a_closure_are_still_refused(self):
        start = CLOSED[0][0]  # last ten minutes before the early close are missing
        self.refused(self.start(et_10(12, 28), drop=[(start - timedelta(minutes=10), start)]))

    def test_unrelated_gap_is_still_refused(self):
        hole = et_10(12, 28) - timedelta(minutes=40)
        self.refused(self.start(et_10(12, 28), drop=[(hole, hole + timedelta(minutes=10))]))

    def test_wrong_phrase_approves_nothing(self):
        service = MarketDataService("projectx-practice")
        with self.assertRaisesRegex(MarketDataUnavailable, "holiday_approval_phrase_required"):
            service.approve_holidays("yes")
        self.assertFalse(service.status()["holiday_closures_approved"])

    def test_launcher_asks_for_approval_separately_from_activation(self):
        from unified import launch
        for second, expected in (("", False), (HOLIDAY_APPROVAL_PHRASE, True)):
            made = []
            service = MarketDataService("projectx-practice", manager_factory=lambda: made.append(1) or 1 / 0)
            answers = iter((ACTIVATION_PHRASE, second))
            with mock.patch("builtins.print"), mock.patch.object(launch, "log"), \
                    mock.patch.dict(sys.modules, {"websocket": mock.Mock()}):  # not in CI
                launch.request_activation(service, ask=lambda _: next(answers), interactive=True,
                                          now=et_10(12, 22))
            self.assertEqual(service.status()["holiday_closures_approved"], expected)
            self.assertEqual(made, [1])

    def test_no_account_id_is_needed(self):
        with mock.patch.dict(os.environ, {"PROJECTX_USERNAME": "u", "PROJECTX_API_KEY": "k"}, clear=True), \
                mock.patch("src.live_projectx.load_simple_env"):
            manager = _practice_manager()
        self.addCleanup(manager.close)
        self.assertFalse(manager.closed)


if __name__ == "__main__":
    unittest.main()
