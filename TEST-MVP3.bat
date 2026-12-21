@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo FAIL: Setup required. Run SETUP-MVP3.bat
  if not defined MVP3_NO_PAUSE pause
  exit /b 1
)
set "PYTHONUTF8=1"
echo === 1 of 2: unit and HTTP integration tests (temporary data only) ===
".venv\Scripts\python.exe" -m pytest -q -p no:cacheprovider -W ignore tests/test_mvp3_journal.py tests/test_mvp3_analytics.py tests/test_mvp3_http.py tests/test_trading_journal.py tests/test_performance_analytics.py tests/test_market_replay.py tests/test_coach_replay.py tests/test_unified_integration.py
if errorlevel 1 goto fail
echo.
echo === 2 of 2: browser walkthrough (needs ports 8766 and 8767 free) ===
".venv\Scripts\python.exe" -m standalone_mvp3.browser_check
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m standalone_mvp3.unified_walkthrough
if errorlevel 1 goto fail
echo.
echo PASS: MVP3 journal, replay and analytics checks
if not defined MVP3_NO_PAUSE pause
exit /b 0
:fail
echo.
echo FAIL: MVP3 checks. Review the first error above.
if not defined MVP3_NO_PAUSE pause
exit /b 1
