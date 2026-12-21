@echo off
setlocal EnableExtensions
cd /d "%~dp0"
rem START-UNIFIED.bat              asks which data to use (synthetic after 15 seconds)
rem START-UNIFIED.bat synthetic    synthetic demo data, port 8870
rem START-UNIFIED.bat practice     ProjectX PRACTICE read-only data, port 8880, own journal folder
if not exist ".venv\Scripts\python.exe" (
  echo FAIL: Environment missing. Run SETUP-UNIFIED.bat first.
  if not defined UNIFIED_NO_PAUSE pause
  exit /b 1
)
set "MODE=%~1"
if not defined MODE (
  echo === Trade Alerts: M01-M07 ===
  echo Read-only. Orders are disabled in every mode.
  echo.
  echo   S  Synthetic demo data
  echo   P  ProjectX PRACTICE data - nothing connects until you type the authorization phrase
  echo.
  choice /c SP /n /t 15 /d S /m "Press S or P (S starts by itself in 15 seconds): "
  if errorlevel 2 (set "MODE=practice") else (set "MODE=synthetic")
)
set "EXTRA="
if defined UNIFIED_NO_BROWSER set "EXTRA=--no-browser"
if /i "%MODE%"=="practice" goto practice
if /i "%MODE%"=="synthetic" goto synthetic
echo FAIL: Unknown mode "%MODE%". Use synthetic or practice.
exit /b 2
:synthetic
echo === Trade Alerts (SYNTHETIC data, orders disabled) ===
".venv\Scripts\python.exe" -m unified.launch --source synthetic --demo %EXTRA%
goto done
:practice
echo === Trade Alerts (ProjectX PRACTICE data, READ-ONLY, orders disabled) ===
echo Nothing connects until you type the authorization phrase. Press Enter to start without connecting.
echo Uses port 8880 and its own journal folder, so a synthetic window can stay open.
".venv\Scripts\python.exe" -m unified.launch --source projectx-practice --request-activation --port 8880 --data-dir "%USERPROFILE%\.trade-alerts\unified-practice" %EXTRA%
:done
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" echo Trade Alerts finished.
if not "%RC%"=="0" echo FAIL: exit code %RC%. Read the message above.
echo Log: %USERPROFILE%\.trade-alerts\logs\launcher.log
if not defined UNIFIED_NO_PAUSE pause
exit /b %RC%
