@echo off
setlocal EnableExtensions
cd /d "%~dp0"
rem SETUP-UNIFIED.bat          full setup: application, ProjectX practice reader, verification browser
rem SETUP-UNIFIED.bat core     application and practice reader only (no browser download)
echo === Trade Alerts setup: modules M01-M07 ===
set "PYTHON=python"
where py >nul 2>nul
if not errorlevel 1 (
  set "PYTHON=py -3"
  py -3.12 -c "import sys" >nul 2>nul
  if not errorlevel 1 set "PYTHON=py -3.12"
)
if not exist ".venv\Scripts\python.exe" (
  echo Creating isolated Python virtual environment...
  %PYTHON% -m venv .venv
  if errorlevel 1 goto fail
) else (
  echo Using the existing .venv. Your .env file and journal folders are not touched.
)
echo Installing the application dependencies...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail
echo Installing the read-only ProjectX practice data reader...
".venv\Scripts\python.exe" -m pip install -r requirements-live-projectx.txt
if errorlevel 1 goto fail
if /i "%~1"=="core" goto verify
echo Installing the browser used by TEST-UNIFIED.bat...
".venv\Scripts\python.exe" -m pip install playwright
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m playwright install chromium
if errorlevel 1 goto fail
:verify
echo Verifying the installation...
".venv\Scripts\python.exe" -c "import yaml, numpy, pandas, pytest, websocket, unified.server, unified.launch, standalone_mvp3.app, standalone_mvp3.backup"
if errorlevel 1 goto fail
echo.
echo PASS: Setup ready. Run START-UNIFIED.bat (or TEST-UNIFIED.bat to verify).
if not defined UNIFIED_NO_PAUSE pause
exit /b 0
:fail
echo.
echo FAIL: Setup did not complete. Check Python 3.11+ and network access, then run it again.
if not defined UNIFIED_NO_PAUSE pause
exit /b 1
