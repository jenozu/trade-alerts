"""M07 completion tests with hand-calculated oracles."""
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from src.journal_ingest import ingest_csv
from src.performance_analytics import PerformanceAnalytics, clock_session
from src.session_storage import SessionStorage
from src.trading_journal import JournalError, TradingJournal
from tests.test_mvp3_journal import OPTIONS, SAMPLE, fill, make


@pytest.fixture
def journal(tmp_path):
    with SessionStorage(tmp_path) as storage:
        yield TradingJournal(storage)


def now():
    return datetime.now(timezone.utc).isoformat()


def report(journal, **kw):
    return PerformanceAnalytics(journal).report(category="practice", cutoff_utc=now(), **kw)


def test_headline_numbers(journal):
    ingest_csv(journal, SAMPLE, commit=True, **OPTIONS)
    s = report(journal)["summary"]
    assert Decimal(s["gross"]["value"]) == -120
    assert Decimal(s["net"]["value"]) == Decimal("-130.5")
    net = s["net_outcomes"]
    assert (net["wins"], net["losses"], Decimal(net["win_rate"])) == (1, 1, Decimal("0.5"))
    assert Decimal(net["average_win"]["value"]) == Decimal("75.5")
    assert Decimal(net["average_loss"]["value"]) == -206
    assert Decimal(net["expectancy"]["value"]) == Decimal("-65.25")
    assert round(Decimal(net["profit_factor"]), 6) == Decimal("0.366505")
    assert Decimal(s["net_equity"]["maximum_drawdown_usd"]) == 206


@pytest.mark.parametrize("group,keys", [
    ("symbol", {"MNQ", "NQ"}), ("direction", {"long", "short"}), ("account", {"sample-a"}),
    ("clock_session", {"rth_open"}), ("session", {None}), ("setup", {None})])
def test_groups(journal, group, keys):
    ingest_csv(journal, SAMPLE, commit=True, **OPTIONS)
    assert {g["key"] for g in report(journal, group_by=group)["groups"]} == keys


def test_filters_and_periods(journal):
    ingest_csv(journal, SAMPLE, commit=True, **OPTIONS)
    only = report(journal, filters={"date_from": "2026-12-15", "account": "sample-a"})
    assert Decimal(only["summary"]["net"]["value"]) == -206
    assert report(journal, filters={"account": "other"})["summary"]["journal_record_count"] == 0
    analytics = PerformanceAnalytics(journal)
    for period, count in (("day", 2), ("week", 1), ("month", 1)):
        result = analytics.longitudinal(category="practice", cutoff_utc=now(), period=period)
        assert len(result["periods"]) == count


def test_unknown_fee_is_not_zero(journal):
    trade = make(journal)
    fill(journal, trade, "buy", 20000, "14:30")
    fill(journal, trade, "sell", 20010, "14:31")
    s = report(journal)["summary"]
    assert Decimal(s["gross"]["value"]) == 20
    assert s["net"]["value"] is None and s["net_equity"]["maximum_drawdown_usd"] is None
    assert s["net_outcomes"]["win_rate"] is None


def test_planned_versus_realized_and_rules(journal):
    for price, followed in ((20010, True), (19990, False)):
        trade = make(journal, planned_at="2026-12-14T14:00:00+00:00", planned_entry=20000,
                     planned_stop=19990, planned_quantity=1, planned_targets=[20020, 20030])
        fill(journal, trade, "buy", 20000, "14:30" if followed else "15:30", commission=0, fees=0)
        fill(journal, trade, "sell", price, "14:31" if followed else "15:31", commission=0, fees=0)
        journal.review(trade, rules=[{"rule": "Honoured the stop", "followed": followed},
                                     {"rule": "Waited", "followed": None}])
    s = report(journal)["summary"]
    rr = s["reward_risk"]
    assert rr["comparable_count"] == 2
    assert Decimal(rr["planned_first_target"]["value"]) == 2
    assert Decimal(rr["planned_final_target"]["value"]) == 3
    assert Decimal(rr["realized_gross_r"]["value"]) == 0
    rule = s["rules"]["by_rule"]["Honoured the stop"]
    assert (rule["followed"], rule["broken"], Decimal(rule["follow_rate"])) == (1, 1, Decimal("0.5"))
    assert Decimal(s["rules"]["net_any_broken"]["expectancy"]["value"]) == -20
    assert s["rules"]["by_rule"]["Waited"]["follow_rate"] is None
    assert s["rules"]["net_all_followed"]["sample_size"] == 0  # one unanswered rule


def test_voided_and_categories_stay_out(journal):
    ingest_csv(journal, SAMPLE, commit=True, **OPTIONS)
    journal.void(journal.list(category="practice")[1]["trade_id"], reason="bad")
    assert Decimal(report(journal)["summary"]["net"]["value"]) == Decimal("75.5")
    other = PerformanceAnalytics(journal).report(category="actual", cutoff_utc=now())
    assert other["summary"]["journal_record_count"] == 0


def test_strategy_context_is_stored_unvalidated(journal):
    context = {"provider": "future-module", "version": "1", "reference_id": "abc"}
    trade = make(journal, strategy_context=context)
    assert journal.get(trade)["strategy_context"]["validated"] is False
    groups = report(journal, group_by="strategy_provider")["groups"]
    assert [g["key"] for g in groups] == ["future-module"]
    with pytest.raises(JournalError):
        make(journal, strategy_context=dict(context, validated=True))


@pytest.mark.parametrize("utc,name", [("2026-12-14T14:31:00+00:00", "rth_open"),
    ("2026-12-14T13:00:00+00:00", "premarket"), ("2026-12-14T09:00:00+00:00", "london"),
    ("2026-12-14T23:30:00+00:00", "asia"), ("2026-12-14T21:30:00+00:00", "post_close")])
def test_clock_session(utc, name):
    assert clock_session(utc) == name
