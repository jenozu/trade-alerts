<#
.SYNOPSIS
  Local environment diagnostics for the MNQ Live First assistant (read-only).
.DESCRIPTION
  Checks tools, the Python virtual environment, required packages, the dashboard
  build, .env presence/gitignore status and the local port. Never prints secret
  values: only whether each .env variable is set. Makes no network calls.
  Exit code 0 = ready for synthetic/mock use, 1 = a required check failed.
#>
[CmdletBinding()]
param([int]$Port = 8765)

$ErrorActionPreference = 'Continue'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Py = Join-Path $Root '.venv\Scripts\python.exe'
$script:Failed = $false
function Report([string]$Name, [bool]$Ok, [string]$Detail, [switch]$Optional) {
    $state = if ($Ok) { 'PASS' } elseif ($Optional) { 'WARN' } else { 'FAIL' }
    if (-not $Ok -and -not $Optional) { $script:Failed = $true }
    $color = @{ PASS = 'Green'; WARN = 'Yellow'; FAIL = 'Red' }[$state]
    Write-Host ('[{0}] {1,-26} {2}' -f $state, $Name, $Detail) -ForegroundColor $color
}
function Version-Of([string]$Exe, [string[]]$VersionArgs) {
    $cmd = Get-Command $Exe -ErrorAction SilentlyContinue
    if (-not $cmd) { return $null }
    try { return ((& $Exe @VersionArgs 2>$null) | Select-Object -First 1).ToString().Trim() } catch { return $null }
}

Write-Host "Trade Alerts environment check  ($Root)" -ForegroundColor Cyan

$git = Version-Of 'git' @('--version');  Report 'Git' ([bool]$git) ($(if ($git) { $git } else { 'not found on PATH' }))
$node = Version-Of 'node' @('--version'); Report 'Node.js' ([bool]$node) ($(if ($node) { $node } else { 'not found (needed only to rebuild the dashboard)' })) -Optional
$npm = Version-Of 'npm' @('--version');   Report 'npm' ([bool]$npm) ($(if ($npm) { $npm } else { 'not found (needed only to rebuild the dashboard)' })) -Optional

$venvOk = Test-Path $Py
Report 'Python venv' $venvOk ($(if ($venvOk) { (& $Py --version 2>&1) } else { "missing: $Py" }))
if ($venvOk) {
    $probe = @'
import importlib, sys, sqlite3
mods = ["pandas","numpy","yaml","pyarrow","fastapi","uvicorn","httpx","websocket"]
out = []
for m in mods:
    try:
        mod = importlib.import_module(m); out.append(f"{m}={getattr(mod,'__version__','ok')}")
    except Exception as e:
        out.append(f"{m}=MISSING")
out.append(f"sqlite={sqlite3.sqlite_version}")
out.append(f"py_ok={sys.version_info >= (3, 11)}")
print(";".join(out))
'@
    # Code is piped on stdin: Windows PowerShell 5.1 mangles quotes in -c arguments.
    $res = ($probe | & $Py - 2>&1 | Select-Object -Last 1).ToString()
    $parts = @{}; foreach ($kv in $res.Split(';')) { $k, $v = $kv.Split('=', 2); $parts[$k] = $v }
    Report 'Python >= 3.11' ($parts['py_ok'] -eq 'True') ''
    foreach ($m in 'pandas','numpy','yaml','pyarrow','fastapi','uvicorn','httpx','websocket') {
        Report "package $m" ($parts[$m] -and $parts[$m] -ne 'MISSING') ($parts[$m])
    }
    Report 'SQLite' ([bool]$parts['sqlite']) ($parts['sqlite'])
}

$dist = Join-Path $Root 'dashboard\dist\index.html'
Report 'Dashboard build' (Test-Path $dist) ($(if (Test-Path $dist) { 'dashboard\dist present' } else { 'run: Start-TradeAlerts.ps1 -Build' }))

$envFile = Join-Path $Root '.env'
if (Test-Path $envFile) {
    Push-Location $Root; & git check-ignore -q .env; $ignored = ($LASTEXITCODE -eq 0); $tracked = [bool](& git ls-files .env); Pop-Location
    Report '.env gitignored' ($ignored -and -not $tracked) ($(if ($tracked) { '.env IS TRACKED BY GIT' } else { '' }))
    $vars = @{}
    foreach ($line in [IO.File]::ReadAllLines($envFile)) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$') { $vars[$Matches[1]] = ($Matches[2].Trim().Length -gt 0) }
    }
    foreach ($k in 'PROJECTX_USERNAME','PROJECTX_API_KEY') {
        Report "$k" ([bool]$vars[$k]) ($(if ($vars[$k]) { 'set (value hidden)' } else { 'blank - live connectivity blocked; synthetic/mock unaffected' })) -Optional
    }
    Report 'PROJECTX_LIVE' $true ($(if ($vars.ContainsKey('PROJECTX_LIVE')) { 'present' } else { 'absent' }))
} else {
    Report '.env' $false 'missing (only needed for live ProjectX)' -Optional
}

$busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
Report "Port $Port" (-not $busy) ($(if ($busy) { "in use by PID $($busy[0].OwningProcess) (app may already be running)" } else { 'free' })) -Optional

if ($script:Failed) { Write-Host 'Result: NOT READY - fix the FAIL items above.' -ForegroundColor Red; exit 1 }
Write-Host 'Result: ready for synthetic/mock use.' -ForegroundColor Green; exit 0
