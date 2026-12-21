# Phase 2 coordinator handoff (2026-12-21): security checks and holiday closures

Supersedes the status and next steps in `2026-12-20-phase2-shared-market-data.md`. PR69 stays a draft. No merge.

## State
- Branch `phase2/shared-market-data-20261220`, tested code `ff9422a`, app version `0.2.2-phase2`.
- A06 security regression and Phase 2 CI both pass on `ff9422a`. Evidence: `docs/verification/2026-12-21-phase2-security-holidays.json`.
- The real ProjectX practice feed has never been activated.

## Done
- A06: 9 failures fixed (1 from this branch, 8 inherited) by pinning actions, not persisting checkout credentials and setting
  read-only permissions in five workflows. No test changed. The parent branch was not modified, so it still fails its 8.
- Christmas/New Year closures through the existing B02 gate, approved by the owner at launch. See `docs/PHASE2_SHARED_MARKET_DATA.md`.
- Confirmed no account ID is needed.

## Owner steps
1. While MNQ is trading, double-click `START-PROJECTX-PRACTICE.bat`.
2. Type `ACTIVATE-PROJECTX-PRACTICE-READ-ONLY`.
3. Holiday prompt: before 2026-12-24 13:15 ET, Enter is enough. From then until 2027-01-10, check
   https://www.cmegroup.com/trading-hours and type `APPROVE-HOLIDAY-CLOSURES`.
4. Read the PASS/FAIL lines (up to 3 minutes). Report: `%USERPROFILE%\.trade-alerts\logs\practice-check.json`.
5. Close the window to disconnect.

## Open
- Owner to confirm the holiday times on CME's page.
- Shortened-session level policy is undecided, so Dec 24 previous-day levels stay unavailable.
- Other holidays (from 2027-01-18) and the roll to MNQM27 need new reviewed entries.
- Three baseline test files still need `fastapi` (pre-existing, not run here).

## Safety
No order or account endpoints, no provider contact by the agent, no merge. `windows-tests/` is untracked and untouched.
