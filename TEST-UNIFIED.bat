@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo FAIL: Setup required. Run SETUP-UNIFIED.bat
 pause
 exit /b 1
)
echo === M01-M07 unified focused integration suite ===
".venv\Scripts\python.exe" -m unittest tests.test_unified_integration -v
if errorlevel 1 goto fail
echo.
echo PASS: Unified HTTP tests and safety gates
exit /b 0
:fail
echo.
echo FAIL: Unified integration tests. Review failed test above.
pause
exit /b 1
