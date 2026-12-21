@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo FAIL: Setup required. Run SETUP-UNIFIED.bat
 pause
 exit /b 1
)
echo === Phase 2 shared market data + M01-M07 regression ===
".venv\Scripts\python.exe" -m unittest tests.test_unified_integration tests.test_phase2_market_data tests.test_practice_rehearsal tests.test_phase2_responsiveness tests.test_phase3_analysis_views tests.test_launcher -v
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pytest -q -p no:warnings tests/test_signed_snr.py tests/test_independent_chart_levels.py tests/test_live_projectx.py tests/test_b02_cme_calendar.py
if errorlevel 1 goto fail
echo.
echo PASS: Phase 2 shared market data, seven-module regression and safety gates
pause
exit /b 0
:fail
echo.
echo FAIL: Review the failed test above.
pause
exit /b 1
