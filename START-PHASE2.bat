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
".venv\Scripts\python.exe" -m unified.launch --source synthetic --demo
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" echo Trade Alerts launcher finished.
if not "%RC%"=="0" echo FAIL: launcher exit code %RC%. Read the message above.
echo Log: %USERPROFILE%\.trade-alerts\logs\launcher.log
pause
exit /b %RC%
