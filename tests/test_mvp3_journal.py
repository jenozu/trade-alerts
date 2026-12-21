"""M06 completion tests. All executions are fabricated."""
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from src import journal_transfer
from src.journal_csv import import_csv
from src.journal_ingest import ingest_csv
from src.session_storage import RecordingError, SessionStorage
from src.trading_journal import JournalError, TradingJournal, manual_instrument

SAMPLE = (Path(__file__).parents[1] / "examples/journal_samples/practice_multi_trade.csv").read_bytes()
OPTIONS = dict(category="practice", source="test", verified=True, synthetic=True)


@pytest.fixture
def journal(tmp_path):
    with SessionStorage(tmp_path) as storage:
        yield TradingJournal(storage)


def trades(journal, category="practice"):
    return journal.list(category=category)


def make(journal, name="MNQZ26", category="practice", direction="long", **kw):
    return journal.create(category=category, direction=direction,
                          instrument=manual_instrument(name, verified=True, synthetic=category != "actual"), **kw)


def fill(journal, trade, side, price, at, quantity=1, **kw):
    return journal.add_fill(trade, side=side, price=price, quantity=quantity,
                            executed_at="2026-12-14T%s:00+00:00" % at, **kw)


@pytest.mark.parametrize("name,gross", [("MNQZ26", 20), ("NQZ26", 200)])
def test_contract_multipliers(journal, name, gross):
    trade = make(journal, name)
    fill(journal, trade, "buy", 20000, "14:30")
    fill(journal, trade, "sell", 20010, "14:31")
    assert Decimal(journal.get(trade)["metrics"]["gross_realized_usd"]) == gross


@pytest.mark.parametrize("bad", ["ESZ26", "MNQ", "NQ99", "MNQZ26 extra"])
def test_unknown_contract_rejected(bad):
    with pytest.raises(JournalError):
        manual_instrument(bad, verified=True)


def test_unverified_contract_and_account_number_rejected(journal):
    with pytest.raises(JournalError):
        manual_instrument("MNQZ26")
    with pytest.raises(JournalError, match="nickname"):
        make(journal, account="PA-12345678")


def test_preview_writes_nothing_then_import_groups_trades(journal):
    preview = ingest_csv(journal, SAMPLE, **OPTIONS)
    assert (preview["imported"], preview["trades_created"], preview["committed"]) == (6, 2, False)
    assert trades(journal) == []
    result = ingest_csv(journal, SAMPLE, commit=True, **OPTIONS)
    assert result["committed"] and not result["errors"]
    long, short = trades(journal)
    assert (long["instrument"]["symbol"], long["direction"], long["account"]) == ("MNQ", "long", "sample-a")
    assert Decimal(long["metrics"]["gross_realized_usd"]) == 80
    assert Decimal(long["metrics"]["net_realized_usd"]) == Decimal("75.5")
    assert (short["instrument"]["symbol"], short["direction"]) == ("NQ", "short")
    assert Decimal(short["metrics"]["net_realized_usd"]) == -206


def test_reimport_adds_nothing(journal):
    ingest_csv(journal, SAMPLE, commit=True, **OPTIONS)
    again = ingest_csv(journal, SAMPLE, commit=True, **OPTIONS)
    assert (again["imported"], again["duplicate"], again["trades_created"]) == (0, 6, 0)
    assert len(trades(journal)) == 2


def test_later_file_closes_the_open_trade_and_skips_overlap(journal):
    head = b"side,timestamp,price,quantity,contract,execution_id\n"
    first = head + b"buy,2026-12-14T14:00:00Z,20000,2,MNQZ26,a\n"
    second = first + b"sell,2026-12-14T14:05:00Z,20002,2,MNQZ26,b\n"
    ingest_csv(journal, first, commit=True, **OPTIONS)
    result = ingest_csv(journal, second, commit=True, **OPTIONS)
    assert (result["imported"], result["duplicate"], result["trades_extended"]) == (1, 1, 1)
    assert len(trades(journal)) == 1 and trades(journal)[0]["metrics"]["status"] == "closed"


def test_same_fill_without_ids_in_another_file_is_refused(journal):
    head = b"side,timestamp,price,quantity,contract\n"
    row = b"buy,2026-12-14T14:00:00Z,20000,1,MNQZ26\n"
    ingest_csv(journal, head + row, commit=True, **OPTIONS)
    result = ingest_csv(journal, head + row + b"sell,2026-12-14T14:05:00Z,20002,1,MNQZ26\n",
                        commit=True, **OPTIONS)
    assert not result["committed"] and "duplicate" in result["errors"][0]["error"]
    assert trades(journal)[0]["metrics"]["status"] == "open"


@pytest.mark.parametrize("row", [
    b"hold,2026-12-14T14:00:00Z,20000,1,MNQZ26",
    b"buy,2026-12-14T14:00:00,20000,1,MNQZ26",   # naive time, no zone
    b"buy,2026-12-14T14:00:00Z,20000.1,1,MNQZ26",
    b"buy,2026-12-14T14:00:00Z,20000,0,MNQZ26",
    b"buy,2026-12-14T14:00:00Z,20000,1,ESZ26",
    b"buy,2099-12-14T14:00:00Z,20000,1,MNQZ26",
    b"buy,2026-12-14T14:00:00Z,20000,1",
])
def test_one_bad_row_rejects_the_whole_file(journal, row):
    content = (b"side,timestamp,price,quantity,contract\n"
               b"buy,2026-12-14T13:00:00Z,20000,1,MNQZ26\n" + row + b"\n")
    result = ingest_csv(journal, content, commit=True, **OPTIONS)
    assert result["errors"] and not result["committed"]
    assert trades(journal) == []


def test_reversal_fill_is_refused(journal):
    content = (b"side,timestamp,price,quantity,contract\n"
               b"buy,2026-12-14T13:00:00Z,20000,1,MNQZ26\nsell,2026-12-14T13:05:00Z,20001,2,MNQZ26\n")
    result = ingest_csv(journal, content, commit=True, **OPTIONS)
    assert "reverses" in result["errors"][0]["error"] and trades(journal) == []


def test_actual_import_rejects_synthetic_and_stays_separate(journal):
    with pytest.raises(JournalError):
        ingest_csv(journal, SAMPLE, category="actual", source="t", verified=True, synthetic=True)
    with pytest.raises(JournalError):
        ingest_csv(journal, SAMPLE, category="replay", source="t")
    result = ingest_csv(journal, SAMPLE, category="actual", source="t", verified=True, commit=True)
    assert result["committed"]
    assert len(trades(journal, "actual")) == 2
    assert trades(journal, "practice") == [] and trades(journal, "replay") == []


def test_extra_columns_are_not_retained(journal):
    content = (b"side,timestamp,price,quantity,contract,AccountHolder\n"
               b"buy,2026-12-14T13:00:00Z,20000,1,MNQZ26,PRIVATE-SENTINEL\n")
    ingest_csv(journal, content, commit=True, **OPTIONS)
    trade = trades(journal)[0]["trade_id"]
    import_csv(journal, make(journal, direction="short"),
               content.replace(b"buy,2026-12-14T13", b"sell,2026-12-14T12"), source="s", scope="s",
               mapping=dict(side="side", timestamp="timestamp", price="price",
                            quantity="quantity", contract="contract"))
    stored = b"".join(r[0] for r in journal.storage._db.execute("SELECT payload FROM journal_records"))
    assert b"PRIVATE-SENTINEL" not in stored
    assert "raw" not in journal.audit(trade)[1]["data"]["provenance"]


def test_amend_keeps_history_and_drops_before_entry_claim(journal):
    trade = make(journal, planned_at="2026-12-14T14:00:00+00:00", planned_entry=20000,
                 planned_stop=19990, planned_quantity=1, planned_targets=[20020])
    fill(journal, trade, "buy", 20000, "14:30")
    fill(journal, trade, "sell", 20010, "14:31")
    assert Decimal(journal.get(trade)["metrics"]["realized_gross_r"]) == 1
    journal.amend(trade, reason="wrong stop typed", planned_stop=19995, setup="retest")
    changed = journal.get(trade)
    assert changed["plan"]["stop"] == "19995" and changed["original_plan"]["stop"] == "19990"
    assert changed["metrics"]["realized_gross_r"] is None
    assert [r["kind"] for r in journal.audit(trade)] == ["create", "fill", "fill", "amend"]
    with pytest.raises(JournalError, match="reason"):
        journal.amend(trade, reason=" ", setup="x")


def test_correct_remove_and_void(journal):
    trade = make(journal)
    fill(journal, trade, "buy", 20000, "14:30", fill_id="in")
    fill(journal, trade, "sell", 20010, "14:31", fill_id="out")
    journal.correct_fill(trade, "out", correction_reason="typo", price=20020)
    assert Decimal(journal.get(trade)["metrics"]["gross_realized_usd"]) == 40
    with pytest.raises(JournalError):
        journal.void_fill(trade, "in", reason="would orphan the exit")
    journal.void_fill(trade, "out", reason="not mine")
    assert journal.get(trade)["metrics"]["status"] == "open"
    journal.void(trade, reason="entered by mistake")
    assert trades(journal) == []
    assert len(journal.list(category="practice", include_voided=True)) == 1
    with pytest.raises(JournalError, match="voided"):
        fill(journal, trade, "sell", 20010, "14:40")


def test_voided_import_can_be_imported_again(journal):
    ingest_csv(journal, SAMPLE, commit=True, **OPTIONS)
    for trade in trades(journal):
        journal.void(trade["trade_id"], reason="wrong account")
    result = ingest_csv(journal, SAMPLE, commit=True, **OPTIONS)
    assert result["committed"] and result["imported"] == 6 and len(trades(journal)) == 2


def test_execution_cannot_close_before_a_recorded_stop_change(journal):
    trade = make(journal)
    fill(journal, trade, "buy", 20000, "14:30")
    journal.add_stop(trade, changed_at="2026-12-14T14:40:00+00:00", stop=19990)
    with pytest.raises(JournalError, match="stop history"):
        fill(journal, trade, "sell", 20010, "14:35")
    assert journal.get(trade)["metrics"]["status"] == "open"


def test_simulator_fills_cannot_be_edited(journal):
    trade = make(journal, category="replay")
    with journal.storage._transaction():
        journal._add_fill(trade, dict(fill_id="sim", side="buy", executed_at="2026-12-14T14:00:00.000000+00:00",
                                      price="20000", quantity=1, commission=None, fees=None, reason=None,
                                      provenance={"source": "synthetic_replay"}), "replay:sim")
    with pytest.raises(JournalError, match="simulator"):
        journal.correct_fill(trade, "sim", correction_reason="better price", price=19000)
    with pytest.raises(JournalError, match="simulator"):
        journal.void_fill(trade, "sim", reason="hide")


def test_existing_journal_migrates_to_allow_practice(tmp_path):
    with SessionStorage(tmp_path) as storage:
        journal = TradingJournal(storage)
        old = make(journal, category="replay")
    # Recreate the pre-MVP3 constraint on a populated database.
    db = sqlite3.connect(tmp_path / "sessions.sqlite3")
    db.executescript("""PRAGMA foreign_keys=OFF; BEGIN;
        CREATE TABLE t(trade_id TEXT PRIMARY KEY, category TEXT NOT NULL CHECK(category IN ('actual','hypothetical','replay')));
        INSERT INTO t SELECT * FROM journal_trades; DROP TABLE journal_trades; ALTER TABLE t RENAME TO journal_trades;
        COMMIT;""")
    db.close()
    with SessionStorage(tmp_path) as storage:
        journal = TradingJournal(storage)
        assert journal.get(old)["category"] == "replay"
        new = make(journal)
        assert journal.get(new)["category"] == "practice"
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            storage._db.execute("DELETE FROM journal_trades")
    saved = list((tmp_path / "backups").glob("before-practice-category-*.sqlite3"))
    assert len(saved) == 1


def test_export_round_trip_and_formula_guard(journal, tmp_path):
    ingest_csv(journal, SAMPLE, commit=True, **OPTIONS)
    journal.amend(trades(journal)[0]["trade_id"], reason="label", setup="=HYPERLINK(1)")
    text = journal_transfer.export_csv(journal, "practice")
    assert "'=HYPERLINK(1)" in text
    with SessionStorage(tmp_path / "copy") as storage:
        other = TradingJournal(storage)
        result = ingest_csv(other, text.encode(), commit=True, **OPTIONS)
        assert result["committed"] and result["imported"] == 6
        nets = sorted(Decimal(t["metrics"]["net_realized_usd"]) for t in other.list(category="practice"))
        assert nets == [-206, Decimal("75.5")]
    history = journal_transfer.export_journal(journal)
    assert history["version"] == 1 and len(history["trades"]) == 2


def test_backup_verify_restore_and_tamper(tmp_path):
    data = tmp_path / "data"
    with SessionStorage(data) as storage:
        journal = TradingJournal(storage)
        ingest_csv(journal, SAMPLE, commit=True, **OPTIONS)
        made = journal_transfer.backup(storage)
        with pytest.raises(RecordingError):
            journal_transfer.restore(made["path"], data)
        make(journal)
    restored = journal_transfer.restore(made["path"], data)
    assert restored["trades"] == 2 and Path(restored["previous"]).is_file()
    with SessionStorage(data) as storage:
        assert len(TradingJournal(storage).list(category="practice")) == 2
    broken = tmp_path / "broken.sqlite3"
    broken.write_bytes(b"not a database")
    with pytest.raises(JournalError):
        journal_transfer.restore(broken, data)
