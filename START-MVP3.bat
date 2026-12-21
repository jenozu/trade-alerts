@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo FAIL: Setup required. Run SETUP-MVP3.bat
  if not defined MVP3_NO_PAUSE pause
  exit /b 1
)
echo Journal:   http://127.0.0.1:8768
echo Analytics: http://127.0.0.1:8768/analytics
echo Your journal is stored in %USERPROFILE%\.trade-alerts\mvp3
echo Press Ctrl+C here to stop.
if not defined MVP3_NO_BROWSER start "" /b powershell -NoProfile -Command "for($i=0;$i -lt 40;$i++){try{Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8768/api/health -TimeoutSec 1 | Out-Null; Start-Process http://127.0.0.1:8768; break}catch{Start-Sleep -Milliseconds 500}}"
".venv\Scripts\python.exe" -m standalone_mvp3.app --demo %*
if errorlevel 1 (
  echo FAIL: The journal did not start. See the message above.
  if not defined MVP3_NO_PAUSE pause
  exit /b 1
)
exit /b 0
