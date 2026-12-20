@echo off
setlocal EnableExtensions
cd /d "%~dp0"
echo === Trade Alerts unified synthetic setup ===
where py >nul 2>nul
if not errorlevel 1 (
  py -3.12 -c "import sys; exit(0)" >nul 2>nul
  if not errorlevel 1 (set "PYTHON=py -3.12") else (set "PYTHON=py -3")
) else (
  set "PYTHON=python"
)
if not exist ".venv\Scripts\python.exe" (
  echo Creating isolated Python virtual environment...
  %PYTHON% -m venv .venv
  if errorlevel 1 goto fail
)
echo Installing required Python dependencies...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail
echo Verifying app imports...
".venv\Scripts\python.exe" -c "import yaml, numpy, pandas, pytest; import unified.server"
if errorlevel 1 goto fail
echo.
echo PASS: Setup ready. Run START-UNIFIED.bat
exit /b 0
:fail
echo.
echo FAIL: Setup did not complete. Check Python 3.11+ and network availability.
exit /b 1
