@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo FAIL: Environment missing. Run SETUP-UNIFIED.bat first.
 pause
 exit /b 1
)
echo === Trade Alerts - ProjectX PRACTICE data for M01, M02 and M04 (READ-ONLY) ===
echo Nothing connects until you type the authorization phrase.
echo Uses its own journal folder and port 8880, so START-PHASE2 can stay open.
".venv\Scripts\python.exe" -m unified.launch --source projectx-practice --request-activation --port 8880 --data-dir "%USERPROFILE%\.trade-alerts\unified-practice"
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" echo Trade Alerts launcher finished.
if not "%RC%"=="0" echo FAIL: launcher exit code %RC%. Read the message above.
echo Log: %USERPROFILE%\.trade-alerts\logs\launcher.log
pause
exit /b %RC%
