@echo off
setlocal EnableExtensions
cd /d "%~dp0"
echo === MVP3 journal and analytics setup (synthetic, local only) ===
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
)
echo Installing dependencies...
".venv\Scripts\python.exe" -m pip install -r requirements.txt tzdata playwright
if errorlevel 1 goto fail
echo Installing the test browser used by TEST-MVP3.bat...
".venv\Scripts\python.exe" -m playwright install chromium
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -c "import pytest, standalone_mvp3.app, standalone_mvp3.backup"
if errorlevel 1 goto fail
echo.
echo PASS: Setup ready. Run START-MVP3.bat or TEST-MVP3.bat
if not defined MVP3_NO_PAUSE pause
exit /b 0
:fail
echo.
echo FAIL: Setup did not complete. Check Python 3.11+ and network access.
if not defined MVP3_NO_PAUSE pause
exit /b 1
