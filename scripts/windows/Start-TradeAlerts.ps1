<#
.SYNOPSIS
  Start the local MNQ Live First dashboard (read-only analysis, loopback only).
.DESCRIPTION
  Validates the environment, optionally rebuilds the dashboard, starts the
  existing application (python -m src.live_first_app) in the background, waits
  for /api/health and opens the dashboard. No orders, no trading endpoints.

  Modes:
    synthetic (default)  engine-generated simulated MNQ session, no credentials
    mock                 real connection manager with in-process mocked provider
    live                 READ-ONLY ProjectX market data; requires -Subscription
                         and a reviewed -ApprovedGaps closure file (see docs).
                         Optional -RolloverStart <reviewed JSON> starts history at the
                         verified contract roll (docs\LIVE_ROLLOVER_STARTUP.md).
                         Optional -SeedClosures <candidate JSON> lists unverified holiday
                         intervals for diagnostics only; grants no permissions
                         (docs\LIVE_FIRST_SNR_REMEDIATION.md).
.EXAMPLE
  .\scripts\windows\Start-TradeAlerts.ps1
.EXAMPLE
  .\scripts\windows\Start-TradeAlerts.ps1 -Build -Mode mock
#>
[CmdletBinding()]
param(
    [ValidateSet('synthetic', 'mock', 'live')][string]$Mode = 'synthetic',
    [ValidateSet('sim', 'live')][string]$Subscription,
    [string]$ApprovedGaps,
    [string]$RolloverStart,
    [string]$SeedClosures,
    [int]$Port = 8765,
    [switch]$Build,
    [switch]$NoBrowser,
    [int]$StartupTimeoutSeconds = 120
)
$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Py = Join-Path $Root '.venv\Scripts\python.exe'
$StateDir = Join-Path $Root 'data\state'
$LogDir = Join-Path $Root 'data\logs'
$PidFile = Join-Path $StateDir 'live-first-app.pid'
$Log = Join-Path $LogDir 'live-first-app.log'
$ErrLog = Join-Path $LogDir 'live-first-app.err.log'
$Url = "http://127.0.0.1:$Port/"
function Fail([string]$Message) { Write-Host "START FAILED: $Message" -ForegroundColor Red; exit 1 }

New-Item -ItemType Directory -Force -Path $StateDir, $LogDir | Out-Null

# Mode-specific guards first (mirror the application's own refusals)
$appArgs = @('-m', 'src.live_first_app', '--mode', $Mode, '--port', "$Port")
if ($Mode -eq 'live') {
    if (-not $Subscription) { Fail 'live mode requires -Subscription sim|live (use sim unless your live entitlement is verified).' }
    if (-not $ApprovedGaps -or -not (Test-Path $ApprovedGaps)) { Fail 'live mode requires -ApprovedGaps <reviewed closure JSON>. There is no default live calendar.' }
    $envFile = Join-Path $Root '.env'
    $set = @{}
    if (Test-Path $envFile) { foreach ($l in [IO.File]::ReadAllLines($envFile)) { if ($l -match '^\s*(PROJECTX_USERNAME|PROJECTX_API_KEY)\s*=(.+)$' -and $Matches[2].Trim()) { $set[$Matches[1]] = $true } } }
    if (-not ($set['PROJECTX_USERNAME'] -and $set['PROJECTX_API_KEY'])) { Fail 'PROJECTX_USERNAME / PROJECTX_API_KEY are blank in .env - not attempting authentication.' }
    $appArgs += @('--subscription', $Subscription, '--approved-gaps', (Resolve-Path $ApprovedGaps).Path)
    if ($RolloverStart) {
        if (-not (Test-Path $RolloverStart)) { Fail "rollover start record not found: $RolloverStart" }
        $appArgs += @('--rollover-start', (Resolve-Path $RolloverStart).Path)
    }
    if ($SeedClosures) {
        if (-not $RolloverStart) { Fail '-SeedClosures requires -RolloverStart.' }
        if (-not (Test-Path $SeedClosures)) { Fail "seed closure file not found: $SeedClosures" }
        $appArgs += @('--seed-closures', (Resolve-Path $SeedClosures).Path)
    }
}

# Already running?
if (Test-Path $PidFile) {
    $old = Get-Process -Id ([int](Get-Content $PidFile -Raw)) -ErrorAction SilentlyContinue
    if ($old) { Write-Host "Already running (PID $($old.Id)) at $Url - use Stop-TradeAlerts.ps1 first." -ForegroundColor Yellow; if (-not $NoBrowser) { Start-Process $Url }; exit 0 }
    Remove-Item $PidFile -Force
}
if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) { Fail "port $Port is already in use. Choose another with -Port." }

# Environment
if (-not (Test-Path $Py)) { Fail "Python virtual environment not found at $Py" }
& $Py -c "import fastapi, uvicorn, httpx, pandas, pyarrow, yaml" 2>$null
if ($LASTEXITCODE -ne 0) { Fail "missing Python packages. Run: .\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-live-integration.txt" }

# Dashboard build
$dist = Join-Path $Root 'dashboard\dist\index.html'
if ($Build -or -not (Test-Path $dist)) {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { Fail 'dashboard is not built and npm is not installed (Node.js 22+).' }
    Write-Host 'Building dashboard...' -ForegroundColor Cyan
    Push-Location (Join-Path $Root 'dashboard')
    try {
        if (-not (Test-Path 'node_modules')) { npm install --no-audit --no-fund; if ($LASTEXITCODE) { Fail 'npm install failed' } }
        npm run build; if ($LASTEXITCODE) { Fail 'dashboard build failed (see output above)' }
    } finally { Pop-Location }
}

# Launch (hidden window, logs under data\logs which is gitignored)
$env:PYTHONPATH = "$Root;$Root\src"
$proc = Start-Process -FilePath $Py -ArgumentList $appArgs -WorkingDirectory $Root -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput $Log -RedirectStandardError $ErrLog
Set-Content -Path $PidFile -Value $proc.Id -Encoding ascii
Write-Host "Starting $Mode mode (PID $($proc.Id))..." -ForegroundColor Cyan

$deadline = (Get-Date).AddSeconds($StartupTimeoutSeconds)
$health = $null
while ((Get-Date) -lt $deadline) {
    if ($proc.HasExited) { break }
    try { $health = Invoke-RestMethod "$($Url)api/health" -TimeoutSec 3; break } catch { Start-Sleep -Milliseconds 800 }
}
if (-not $health) {
    Write-Host 'Last log lines:' -ForegroundColor Yellow
    if (Test-Path $ErrLog) { Get-Content $ErrLog -Tail 15 }
    if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    Fail "the application did not answer on $Url within $StartupTimeoutSeconds s."
}
Write-Host ("Running: {0}   mode={1} status={2} read_only={3}" -f $Url, $health.mode, $health.status, $health.read_only) -ForegroundColor Green
Write-Host 'First synthetic warm-up takes about 15-30 s before analysis appears.'
Write-Host "Logs: $ErrLog"
Write-Host 'Stop:  .\scripts\windows\Stop-TradeAlerts.ps1'
if (-not $NoBrowser) { Start-Process $Url }
