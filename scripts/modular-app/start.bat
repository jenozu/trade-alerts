@echo off
setlocal
cd /d "%~dp0\..\.."
echo Starting Trading Assistant on http://127.0.0.1:8765
python app_modular\server.py
