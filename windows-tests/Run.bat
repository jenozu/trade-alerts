@echo off
setlocal
cd /d "%~dp0"
set "PY=python"
if exist "..\.venv\Scripts\python.exe" set "PY=..\.venv\Scripts\python.exe"
"%PY%" runner.py %*
set "RC=%errorlevel%"
if "%RC%"=="0" (echo PASS - requested checks completed) else (echo FAILED - see output above)
pause
exit /b %RC%
