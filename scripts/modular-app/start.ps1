$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Write-Host "Starting Trading Assistant on http://127.0.0.1:8765"
python (Join-Path $root 'app_modular/server.py')
