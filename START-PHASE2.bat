@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo FAIL: Environment missing. Run SETUP-UNIFIED.bat first.
 pause
 exit /b 1
)
echo === Trade Alerts Phase 2 - shared read-only market data (SYNTHETIC) ===
echo M01, M02 and M04 read one shared market-data service. Orders are disabled.
echo Open http://127.0.0.1:8870  - leave this window open; Ctrl+C stops the app.
start "" "http://127.0.0.1:8870"
".venv\Scripts\python.exe" -m unified.server --port 8870 --demo --source synthetic
if errorlevel 1 (
 echo FAIL: App terminated with an error. Check port 8870 and dependencies.
 pause
 exit /b 1
)
endlocal
