# M06 / M07 standalone handoff
Draft PR66 targets modular (base acc6f10c64fa92a689980bf640913124d03a2d72). PR64 remains intact. Implementation checkpoint 20bf6c60c851eb6c5957f63991ee7de5f4962a3e; hosted browser run 50565235831 queued when recorded. No acceptance claimed.
From repository root, install requirements and tzdata. Run independently:
- python -m standalone_mvp3.journal --demo ; open http://127.0.0.1:8766
- python -m standalone_mvp3.analytics ; open http://127.0.0.1:8767
M07 accepts generic execution CSV with side,timestamp,price,quantity,contract and optional commission,fees,execution_id. One trade per import; separate data directories ~/.trade-alerts/m06 and m07. No other running service required. Actual metadata must be verified manually. Do not import confidential records until privacy and backup review.
Changed files: standalone_mvp3 package and isolated verification workflow only. Existing engines unchanged. Browser smoke test launches each tool sequentially and imports a synthetic closed trade into M07. Full partial exit and replay walkthrough, duplicate import handling, backup/restore, privacy review and D06 independent acceptance remain outstanding. No main merge, provider or live activation.
Resume: inspect exact head CI logs, fix demonstrated failures, extend browser tests to partial exits and recovery, verify duplicate imports and atomic persistence, then publish exact checkpoint and D06 evidence. No unified integration.

## MVP3 completion

See [docs/MVP3_JOURNAL_ANALYTICS.md](../docs/MVP3_JOURNAL_ANALYTICS.md). Combined app: `python -m standalone_mvp3.app --demo` on port 8768.
