@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo FAIL: Environment missing. Run SETUP-UNIFIED.bat first.
 pause
 exit /b 1
)
echo Starting unified synthetic Trade Alerts at http://127.0.0.1:8870
start "" "http://127.0.0.1:8870"
".venv\Scripts\python.exe" -m unified.server --port 8870 --demo
if errorlevel 1 (
 echo FAIL: App terminated with an error. Check port 8870 and dependencies.
 pause
 exit /b 1
)
endlocal
