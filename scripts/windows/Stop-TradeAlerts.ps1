<#
.SYNOPSIS
  Stop the local MNQ Live First dashboard started by Start-TradeAlerts.ps1.
.DESCRIPTION
  Stops only the process recorded in data\state\live-first-app.pid, after
  confirming it is this repository's python running src.live_first_app.
  The runtime holds analysis in memory only; nothing needs flushing.
#>
[CmdletBinding()]
param()
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$PidFile = Join-Path $Root 'data\state\live-first-app.pid'
if (-not (Test-Path $PidFile)) { Write-Host 'Not running (no PID file).' -ForegroundColor Yellow; exit 0 }
$procId = [int](Get-Content $PidFile -Raw)
$cim = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -ErrorAction SilentlyContinue
if (-not $cim) { Remove-Item $PidFile -Force; Write-Host 'Not running (stale PID file removed).' -ForegroundColor Yellow; exit 0 }
if ($cim.CommandLine -notmatch 'src\.live_first_app') {
    Write-Host "PID $procId is not the Trade Alerts app; leaving it alone and removing the stale PID file." -ForegroundColor Yellow
    Remove-Item $PidFile -Force; exit 1
}
Stop-Process -Id $procId -Force
$null = Wait-Process -Id $procId -Timeout 10 -ErrorAction SilentlyContinue
Remove-Item $PidFile -Force
Write-Host "Stopped (PID $procId)." -ForegroundColor Green
