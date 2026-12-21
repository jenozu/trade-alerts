# M06 Trading Journal and M07 Performance Analytics

Local, loopback-only. No provider, broker, account or order interface.

## Windows

M06 and M07 are tabs of the single application: see `docs/CONSOLIDATED_APPLICATION.md`
(`SETUP-UNIFIED.bat`, `START-UNIFIED.bat`, `TEST-UNIFIED.bat`).

The unified app keeps its journal in `%USERPROFILE%\.trade-alerts\unified` (practice data:
`%USERPROFILE%\.trade-alerts\unified-practice`). Running the standalone pages directly
(`python -m standalone_mvp3.app`) uses `%USERPROFILE%\.trade-alerts\mvp3` and port 8768;
use `--data-dir` to point at another journal.
Only one process can have a journal open. A folder inside this repository is refused.

## Ledgers

| Category | Meaning | Executions |
|---|---|---|
| actual | Real trades you record yourself | Manual or CSV; synthetic contracts refused |
| practice | Paper or sim-account trades | Manual or CSV |
| replay | Synthetic replay engine | Simulator fills cannot be edited or removed |
| hypothetical | Ideas | None |

Totals are never combined across categories.

## Contracts and money

MNQ is USD 2 per point, NQ USD 20; both use a 0.25 tick. Matching is FIFO, so scale-ins and
partial exits are supported. Net is gross less recorded commission and fees. A blank cost is
*unknown*, not zero: net totals and the net curve are then shown as incomplete.

## CSV import

Whole-file import (Import tab) needs `side,timestamp,price,quantity,contract`; optional
`execution_id,commission,fees,reason,account`. Header names must match (any letter case).
Times without an offset need a time zone. Rows are grouped flat-to-flat per account and
contract. Preview runs the real import and rolls it back. Any bad row rejects the file.

Duplicates: the same execution ID, or the same row of the same file, is skipped. Without IDs,
identical time/side/price/quantity from a *different* file is refused for you to reconcile.
A single row that reverses a position (long 1, sell 2) is refused: split it into two rows.

Only mapped columns are stored. Sample: `examples/journal_samples/`. No broker export format
has been validated; test one with a sanitized sample before relying on it.

## Editing

Click a ledger row to review it. Edits, corrections, removals and voids all append to the
history and need a reason. Changing planned prices keeps the original plan and marks the new
one as made now, so it cannot claim to be a before-entry plan.

## Analytics definitions

- Win rate, expectancy, average winner/loser: closed trades with a known net.
- Profit factor: sum of winners / sum of losers; undefined with no losers.
- Drawdown: fall from the highest cumulative realized net, starting at zero. Not an account balance.
- Trading date rolls over at 18:00 ET. No holiday calendar.
- Session by entry clock is a fixed ET bucket; "Session as recorded" is what you entered.
- Planned reward:risk and realized R need entry, stop, contracts and a plan time before entry.
- Rule results are your own answers. Unanswered is never counted as followed.

## Export, backup, restore

Export CSV (re-importable into an empty journal) or full-history JSON from the Import tab.
These files hold private data. The CSV does not carry plans, notes or reviews.

"Create backup now" writes a verified SQLite copy to `<data folder>\backups`. To restore,
close the app first:

```powershell
.venv\Scripts\python.exe -m standalone_mvp3.backup verify <backup file>
.venv\Scripts\python.exe -m standalone_mvp3.backup restore <backup file>
```

Restore saves the current journal to `backups\before-restore-*.sqlite3` first.

## Privacy

The database and backups are **not encrypted**; anyone who can read your Windows profile can
read them. Requests from other hosts or origins are refused. Nothing is logged or sent out.
Use account nicknames; long digit runs are rejected.

## Future strategy context

`POST /api/journal/create` (or `amend`) accepts
`strategy_context = {provider, version, reference_id, captured_at?, summary?}`. It is stored
with `validated: false`, can be grouped by provider, and influences no calculation. M03 and M05
are not required.

## Limits

- MFE/MAE only for one entry and one full exit linked to recorded candles.
- Replay uses the synthetic recorded session only.
- Import: 2000 executions and about 1 MB per file.
- Once a journal has been opened by this version it allows the `practice` category; a copy is
  saved to `backups\before-practice-category-*.sqlite3` first. Older builds do not list
  practice trades.
