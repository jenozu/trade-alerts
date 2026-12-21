@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo FAIL: Environment missing. Run SETUP-UNIFIED.bat first.
 pause
 exit /b 1
)
echo === Trade Alerts Phase 2 - ProjectX PRACTICE source PREPARED, NOT ACTIVATED ===
echo The provider is NOT contacted. M01/M02/M04 demo calculations will report
echo "market data unavailable: prepared_not_activated". Manual JSON input still works.
echo No orders, no production, no live account. See docs\PHASE2_SHARED_MARKET_DATA.md
start "" "http://127.0.0.1:8870"
".venv\Scripts\python.exe" -m unified.server --port 8870 --source projectx-practice
if errorlevel 1 (
 echo FAIL: App terminated with an error. Check port 8870 and dependencies.
 pause
 exit /b 1
)
endlocal
