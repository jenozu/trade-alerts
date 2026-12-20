@echo off
setlocal
cd /d "%~dp0"
set "PY=python"
if exist "..\.venv\Scripts\python.exe" set "PY=..\.venv\Scripts\python.exe"
if not exist "runner.py" (
 echo FAILED: runner.py missing
 pause
 exit /b 1
)
for %%M in (M01 M02 M03 M04 M05 M06 M07 all launch) do (
 >"Test-%%M.bat" echo @echo off
 >>"Test-%%M.bat" echo cd /d "%%~dp0"
 >>"Test-%%M.bat" echo call Run.bat %%M
)
call Run.bat setup
exit /b %errorlevel%
