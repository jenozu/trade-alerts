@echo off
setlocal EnableExtensions
cd /d "%~dp0"
rem TEST-UNIFIED.bat         focused checks for all seven modules, synthetic data only, no credentials
rem TEST-UNIFIED.bat full    the above plus the entire repository test suite (about 15 minutes)
if not exist ".venv\Scripts\python.exe" (
  echo FAIL: Setup required. Run SETUP-UNIFIED.bat
  if not defined UNIFIED_NO_PAUSE pause
  exit /b 1
)
set "PY=.venv\Scripts\python.exe"
echo === 1: unified, shared market data, M03/M05 views and launcher ===
%PY% -m unittest tests.test_unified_integration tests.test_phase2_market_data tests.test_practice_rehearsal tests.test_phase2_responsiveness tests.test_phase3_analysis_views tests.test_launcher
if errorlevel 1 goto fail
echo.
echo === 2: engines, ProjectX adapter, journal and analytics ===
%PY% -m pytest -q -p no:warnings tests/test_signed_snr.py tests/test_independent_chart_levels.py tests/test_premarket_scenario_report.py tests/test_live_projectx.py tests/test_b02_cme_calendar.py tests/test_trading_journal.py tests/test_performance_analytics.py tests/test_session_storage.py tests/test_mvp3_journal.py tests/test_mvp3_analytics.py tests/test_mvp3_http.py
if errorlevel 1 goto fail
set "PYTHONPATH=%CD%"
%PY% standalone/m05/test_monitor.py
if errorlevel 1 goto fail
echo.
echo === 3: browser checks (ports 8766 and 8767 must be free) ===
%PY% -m unified.browser_check
if errorlevel 1 goto fail
%PY% -m standalone_mvp3.browser_check
if errorlevel 1 goto fail
%PY% -m standalone_mvp3.unified_walkthrough
if errorlevel 1 goto fail
if /i not "%~1"=="full" goto pass
echo.
echo === 4: entire repository test suite ===
%PY% -m pytest -q
if errorlevel 1 goto fail
:pass
echo.
echo PASS: Trade Alerts M01-M07 checks
if not defined UNIFIED_NO_PAUSE pause
exit /b 0
:fail
echo.
echo FAIL: A check above failed. Nothing was changed on your machine except temporary test folders.
if not defined UNIFIED_NO_PAUSE pause
exit /b 1
