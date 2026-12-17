<#
.SYNOPSIS
  Read-only ProjectX connectivity diagnostic (run during an open market session).
.DESCRIPTION
  Stage 1 (REST, scripts/healthcheck.py): API-key login, exact active MNQ contract,
          last 15 minutes of 1m bars and freshness.
  Stage 2 (MarketHub, scripts/projectx_live_diagnostic.py): history warmup plus
          quote and market-trade subscriptions observed for -Seconds.
  Uses only existing project code. No order/account endpoints, no data written.
  Output never contains the API key, session token, user name or prices.
  Refuses to run while PROJECTX_USERNAME or PROJECTX_API_KEY is blank.
.EXAMPLE
  .\scripts\windows\Test-ProjectXConnection.ps1
.EXAMPLE
  .\scripts\windows\Test-ProjectXConnection.ps1 -Subscription live -Seconds 180
#>
[CmdletBinding()]
param(
    [ValidateSet('sim', 'live')][string]$Subscription = 'sim',
    [int]$Seconds = 120,
    [switch]$RestOnly
)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Py = Join-Path $Root '.venv\Scripts\python.exe'
$envFile = Join-Path $Root '.env'
function Fail([string]$m) { Write-Host "NOT RUN: $m" -ForegroundColor Red; exit 2 }

if (-not (Test-Path $envFile)) { Fail '.env not found in the repository root.' }
Push-Location $Root
try {
    & git check-ignore -q .env; if ($LASTEXITCODE -ne 0) { Fail '.env is not gitignored.' }
    $set = @{}
    foreach ($l in [IO.File]::ReadAllLines($envFile)) {
        if ($l -match '^\s*(PROJECTX_USERNAME|PROJECTX_API_KEY)\s*=(.*)$') { $set[$Matches[1]] = ($Matches[2].Trim().Length -gt 0) }
    }
    if (-not ($set['PROJECTX_USERNAME'] -and $set['PROJECTX_API_KEY'])) { Fail 'PROJECTX_USERNAME and/or PROJECTX_API_KEY are blank in .env. No authentication attempted.' }

    $env:PYTHONPATH = "$Root;$Root\src"
    Write-Host "Stage 1/2 - REST login, active MNQ contract, recent bars ($(Get-Date -Format 'yyyy-MM-dd HH:mm') local)" -ForegroundColor Cyan
    $code = @'
import sys, json
sys.path[:0] = ["src", "scripts"]
from projectx_client import load_simple_env
load_simple_env(".env")
import healthcheck
report = healthcheck.run_health_checks()
for c in report["checks"]:
    print(f"[{c['status']}] {c['name']:<18} {c['message']}")
print("REST RESULT:", report["status"])
sys.exit(report["exit_code"])
'@
    # Code is piped on stdin: Windows PowerShell 5.1 mangles quotes in -c arguments.
    $code | & $Py -
    $rest = $LASTEXITCODE
    if ($rest -ne 0) { Write-Host 'Stage 1 did not pass. market_freshness fails outside trading hours; projectx_auth FAIL shows only the exception type.' -ForegroundColor Yellow }
    if ($RestOnly) { exit $rest }

    Write-Host "Stage 2/2 - MarketHub quotes + trades, subscription=$Subscription, $Seconds s (close other API stream clients first)" -ForegroundColor Cyan
    & $Py -m scripts.projectx_live_diagnostic --subscription $Subscription --seconds $Seconds
    $hub = $LASTEXITCODE
    Write-Host ("Summary: REST={0}  MarketHub={1}  (0 = pass)" -f $rest, $hub) -ForegroundColor $(if ($rest -eq 0 -and $hub -eq 0) { 'Green' } else { 'Yellow' })
    Write-Host 'This is a connectivity check only - not freshness certification, SNR parity or strategy readiness.'
    exit ([int]($rest -ne 0 -or $hub -ne 0))
} finally { Pop-Location }
