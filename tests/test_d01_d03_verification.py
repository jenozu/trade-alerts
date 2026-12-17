"""D01–D03 synthetic verification oracles (Trade Brain PR10 D02-S01, D02-S02, D03-S01).

All instruments, prices, fees and times are fabricated; no provider or account access.
"""
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from src.performance_analytics import PerformanceAnalytics
from src.session_storage import SessionStorage
from src.trading_journal import JournalError, TradingJournal
from tests.test_session_storage import later, ready
from tests.test_trading_journal import add, create


def D(m, k):
    return None if m[k] is None else Decimal(m[k])


def mirror(p):
    return 40000 - p


@pytest.mark.parametrize("direction", ["long", "short"])
def test_d02_s01_fifo_partials_costs_oracle(tmp_path, direction):
    px = (lambda p: p) if direction == "long" else mirror
    entry, exit_ = ("buy", "sell") if direction == "long" else ("sell", "buy")
    with SessionStorage(tmp_path) as store:
        j = TradingJournal(store)
        t = create(j, direction)
        add(j, t, entry, 2, px(20000), commission=2, fees=0)
        add(j, t, entry, 1, px(20005), 1, commission=1, fees=0)
        add(j, t, exit_, 1, px(20010), 2, commission=1, fees=0)
        m = j.get(t)["metrics"]
        assert D(m, "gross_realized_usd") == 20 and D(m, "net_realized_usd") == 18
        assert m["status"] != "closed"
        add(j, t, exit_, 2, px(20008), 3, commission=2, fees=0)
        m = j.get(t)["metrics"]
        # FIFO: 1@20000->20010 = $20; 1@20000->20008 = $16; 1@20005->20008 = $6.
        assert D(m, "gross_realized_usd") == 42
        assert D(m, "net_realized_usd") == 36
        assert m["status"] == "closed"


def test_d02_s01_unknown_fee_never_zero_and_explicit_zero_distinct(tmp_path):
    with SessionStorage(tmp_path) as store:
        j = TradingJournal(store)
        t = create(j)
        add(j, t, "buy", 2, 20000, commission=2, fees=0)
        add(j, t, "buy", 1, 20005, 1)  # commission/fees unknown
        add(j, t, "sell", 1, 20010, 2, commission=1, fees=0)
        assert D(j.get(t)["metrics"], "net_realized_usd") == 18
        add(j, t, "sell", 2, 20008, 3, commission=2, fees=0)
        m = j.get(t)["metrics"]
        assert D(m, "gross_realized_usd") == 42 and m["net_realized_usd"] is None
        z = create(j)
        add(j, z, "buy", 1, 20000, commission=0, fees=0)
        add(j, z, "sell", 1, 20001, 1, commission=0, fees=0)
        assert D(j.get(z)["metrics"], "net_realized_usd") == 2


@pytest.mark.parametrize("q,p", [(Decimal("1.5"), 20000), (1, "20000.10"), (0, 20000)])
def test_d02_s01_rejects_fractional_offtick_zero(tmp_path, q, p):
    with SessionStorage(tmp_path) as store:
        j = TradingJournal(store)
        t = create(j)
        with pytest.raises((JournalError, ValueError, TypeError)):
            add(j, t, "buy", q, p)


def test_d02_s02_fill_cannot_strand_stop_outside_holding_interval(tmp_path):
    with SessionStorage(tmp_path) as store:
        j = TradingJournal(store)
        t = create(j)
        add(j, t, "buy", 1, 20000, 0)
        j.add_stop(t, changed_at=later(20), stop=19990, reason="synthetic")
        before = j.history(t)
        with pytest.raises(JournalError, match="stop history"):
            add(j, t, "sell", 1, 20004, 10)  # exit before the recorded stop change
        assert j.history(t) == before
        # Valid partial exits around the stop remain accepted.
        u = create(j)
        add(j, u, "buy", 2, 20000, 0)
        add(j, u, "sell", 1, 20002, 5)
        j.add_stop(u, changed_at=later(10), stop=19995, reason="synthetic")
        add(j, u, "sell", 1, 20004, 15)
        assert j.get(u)["metrics"]["status"] == "closed"


def test_d03_s01_report_totals_drawdown_and_unknown_net(tmp_path):
    with SessionStorage(tmp_path) as store:
        j = TradingJournal(store)
        for i, (exit_px, fee) in enumerate([(20019, 1), (19996, 1), (20001, 1)]):
            t = create(j)
            add(j, t, "buy", 1, 20000, i * 100, commission=fee, fees=0)
            add(j, t, "sell", 1, exit_px, i * 100 + 50, commission=fee, fees=0)
        # nets: 38-2=36, -8-2=-10, 2-2=0
        # Journal cutoff is wall-clock recognition time, distinct from execution time.
        cutoff = datetime.now(timezone.utc).isoformat()
        rep = PerformanceAnalytics(j).report(category="actual", cutoff_utc=cutoff)
        s = rep["summary"]
        assert Decimal(s["net"]["value"]) == 26
        assert Decimal(s["net_equity"]["maximum_drawdown_usd"]) == 10
        assert rep["limitations"]
        t = create(j)
        add(j, t, "buy", 1, 20000, 400)
        add(j, t, "sell", 1, 20004, 450)
        cutoff = datetime.now(timezone.utc).isoformat()
        s = PerformanceAnalytics(j).report(category="actual", cutoff_utc=cutoff)["summary"]
        assert s["net"]["value"] is None and s["net"]["known_count"] == 3
        assert s["net_equity"]["maximum_drawdown_usd"] is None
        assert Decimal(s["gross"]["value"]) == 32 + 8
        assert PerformanceAnalytics(j).report(category="hypothetical",
                                              cutoff_utc=cutoff)["summary"]["gross"]["sample_size"] == 0
