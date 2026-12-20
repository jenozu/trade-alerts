import unittest
from app_modular.strategy_monitor import PracticeMonitor, SEQUENCES, demo_trace


def observation(stamp, **extra):
    return {
        "as_of": stamp, "bar_available_at": stamp, "evidence_available_at": stamp,
        "contract": "SYNTH:MNQ:DEMO", "fresh": True, "completed": True,
        "evidence_complete": True, "evidence_provenance": "validated_synthetic_fixture",
        **extra,
    }


class StrategyMonitorTests(unittest.TestCase):
    def test_both_sequences_are_observable_and_never_entry_eligible(self):
        for family in SEQUENCES:
            with self.subTest(family=family):
                trace = demo_trace(family)
                self.assertEqual([s["state"] for s in trace], list(SEQUENCES[family]))
                self.assertTrue(all(not s["entry_eligible"] for s in trace))
                self.assertEqual(trace[-1]["label"], "HOLD_OFF")
                self.assertEqual(trace[-1]["events"][-1]["kind"], "sequence_complete_entry_withheld")

    def test_cannot_skip_or_replay_transition(self):
        monitor = PracticeMonitor("id", "continuation", "long")
        t0 = "2026-12-18T09:30:00-05:00"
        t1 = "2026-12-18T09:31:00-05:00"
        self.assertEqual(monitor.consume(observation(t0, evidence="MICRO_BOS"))["state"], "ARMED")
        self.assertEqual(monitor.consume(observation(t0, evidence="LEVEL_REACHED"))["state"], "ARMED")
        self.assertEqual(monitor.consume(observation(t1, evidence="LEVEL_REACHED"))["state"], "LEVEL_REACHED")

    def test_stale_provisional_and_unverified_evidence_withheld(self):
        monitor = PracticeMonitor("id", "reversal", "short")
        for minute, extras in enumerate([
            {"fresh": False}, {"completed": False},
            {"evidence_complete": False}, {"evidence_provenance": None},
        ], start=30):
            stamp = f"2026-12-18T09:{minute}:00-05:00"
            self.assertEqual(monitor.consume(observation(stamp, evidence="LIQUIDITY_REACHED", **extras))["state"], "ARMED")

    def test_mismatched_contract_is_terminal(self):
        monitor = PracticeMonitor("id", "reversal", "long")
        t0, t1 = "2026-12-18T09:30:00-05:00", "2026-12-18T09:31:00-05:00"
        self.assertEqual(monitor.consume(observation(t0, contract="OTHER"))["state"], "NO_ANALYSIS")
        self.assertEqual(monitor.consume(observation(t1, evidence="LIQUIDITY_REACHED"))["state"], "NO_ANALYSIS")

    def test_entry_window_half_open_and_notifications_deduplicate(self):
        monitor = PracticeMonitor("id", "continuation", "long")
        stamp = "2026-12-18T10:30:00-05:00"
        self.assertEqual(monitor.consume(observation(stamp, evidence="LEVEL_REACHED"))["state"], "EXPIRED")
        self.assertEqual(len(monitor.consume(observation(stamp, evidence="LEVEL_REACHED"))["events"]), 1)

    def test_future_receipt_and_repeated_bar_blocked(self):
        monitor = PracticeMonitor("id", "continuation", "long")
        t0, t1, t2 = ("2026-12-18T09:30:00-05:00",
                       "2026-12-18T09:31:00-05:00",
                       "2026-12-18T09:32:00-05:00")
        self.assertEqual(monitor.consume(observation(t0, bar_available_at=t1, evidence="LEVEL_REACHED"))["state"], "ARMED")
        self.assertEqual(monitor.consume(observation(t1, evidence="LEVEL_REACHED"))["state"], "LEVEL_REACHED")
        self.assertEqual(monitor.consume(observation(t2, bar_available_at=t1, evidence="DISPLACEMENT_BREAK"))["state"], "LEVEL_REACHED")

    def test_invalidation_prevents_rearm(self):
        monitor = PracticeMonitor("id", "reversal", "short")
        t0, t1 = "2026-12-18T09:30:00-05:00", "2026-12-18T09:31:00-05:00"
        self.assertEqual(monitor.consume(observation(t0, invalidated=True))["state"], "INVALIDATED")
        self.assertEqual(monitor.consume(observation(t1, evidence="LIQUIDITY_REACHED"))["state"], "INVALIDATED")

    def test_timezone_required(self):
        monitor = PracticeMonitor("id", "reversal", "short")
        with self.assertRaises(ValueError):
            monitor.consume(observation("2026-12-18T09:30:00", evidence="LIQUIDITY_REACHED"))


if __name__ == "__main__":
    unittest.main()
