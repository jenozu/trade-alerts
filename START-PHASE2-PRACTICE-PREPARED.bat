@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo FAIL: Environment missing. Run SETUP-UNIFIED.bat first.
 pause
 exit /b 1
)
echo === Trade Alerts Phase 2 - ProjectX PRACTICE source PREPARED, NOT ACTIVATED ===
echo The provider is NOT contacted. M01/M02/M04 report prepared_not_activated.
echo No orders, no production, no live account. See docs\PHASE2_SHARED_MARKET_DATA.md
".venv\Scripts\python.exe" -m unified.launch --source projectx-practice
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" echo Trade Alerts launcher finished.
if not "%RC%"=="0" echo FAIL: launcher exit code %RC%. Read the message above.
echo Log: %USERPROFILE%\.trade-alerts\logs\launcher.log
pause
exit /b %RC%
