# Recovered B02 Windows runner; synthetic/mock only; not execution-certified.
param([string]$Repo=(Get-Location).Path,[string]$Out=(Join-Path $HOME 'B02-results'),[string]$Python='python',[switch]$HostedFullVerified)
$ErrorActionPreference='Stop'
$Sha='cb2be18603bcef489a158db2480ea1fc017eb071'
$Branch='recovery/b02-d1-d2-WIP-unverified-cb2be18'
$Root=Join-Path $Out ('cb2be18-'+[guid]::NewGuid().ToString('N'))
$Evidence=Join-Path $Root 'evidence'
New-Item -ItemType Directory -Path $Evidence -Force | Out-Null
$Root=(Resolve-Path $Root).Path
$Evidence=Join-Path $Root 'evidence'
$Clone=Join-Path $Root 'checkout'
$Py=Join-Path $Root 'venv\Scripts\python.exe'
$Rows=New-Object System.Collections.ArrayList
$Failure=$null
function Invoke-Checked([string]$Exe,[string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed ($LASTEXITCODE)" }
}
function Run-Tests([string]$Name,[string[]]$Targets) {
    $Log=Join-Path $Evidence "$Name.log"
    $Xml=Join-Path $Evidence "$Name.xml"
    $Start=Get-Date
    $Arguments=@('-m','pytest','-q','-p','no:cacheprovider',"--junitxml=$Xml")+$Targets
    & $Py -c 'import subprocess,sys; f=open(sys.argv[1],"wb"); sys.exit(subprocess.call(sys.argv[2:],stdout=f,stderr=subprocess.STDOUT))' $Log $Py @Arguments
    $Code=$LASTEXITCODE
    if (-not (Test-Path $Xml)) { $Code=99 }
    [void]$Rows.Add([ordered]@{name=$Name;exit_code=$Code;seconds=[math]::Round(((Get-Date)-$Start).TotalSeconds,2);targets=$Targets;log="$Name.log";junit="$Name.xml"})
    Write-Host "$Name : $Code"
}
try {
    $Repo=(Resolve-Path $Repo).Path
    $Ref='refs/heads/'+$Branch+':refs/remotes/origin/'+$Branch
    Invoke-Checked 'git' @('-C',$Repo,'fetch','origin',$Ref)
    Invoke-Checked 'git' @('-c','core.autocrlf=true','clone','--no-hardlinks','--no-checkout',$Repo,$Clone)
    Invoke-Checked 'git' @('-C',$Clone,'config','core.autocrlf','true')
    Invoke-Checked 'git' @('-C',$Clone,'checkout','--detach',$Sha)
    $Head=(& git -C $Clone rev-parse HEAD).Trim()
    if ($Head -ne $Sha) { throw 'Wrong SHA' }
    $HasCrlf=[Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes((Join-Path $Clone 'src\structure.py'))).Contains([string][char]13+[char]10)
    @{head=$Head;structure_py_crlf=$HasCrlf;core_autocrlf=(& git -C $Clone config core.autocrlf);hosted_full_skip_requested=[bool]$HostedFullVerified} | ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $Evidence 'checkout.json')
    if (-not $HasCrlf) { throw 'CRLF conversion not reproduced' }
    Invoke-Checked $Python @('-m','venv',(Join-Path $Root 'venv'))
    Push-Location $Clone
    try {
        Invoke-Checked $Py @('-m','pip','install','-r','requirements.txt','-r','requirements-live-integration.txt','playwright')
        & $Py -m pip freeze | Set-Content -Encoding UTF8 (Join-Path $Evidence 'dependencies.txt')
        & $Py --version | Set-Content -Encoding UTF8 (Join-Path $Evidence 'python.txt')
        $env:GIT_AUTHOR_NAME='CI Fixture'; $env:GIT_AUTHOR_EMAIL='ci-fixture@example.invalid'
        $env:GIT_COMMITTER_NAME='CI Fixture'; $env:GIT_COMMITTER_EMAIL='ci-fixture@example.invalid'
        Run-Tests 'focused-runtime-calendar' @('tests/test_b02_context_first.py','tests/test_b02_refresh_partial.py','tests/test_b02_cme_calendar.py','tests/test_a07_combined_runtime.py','tests/test_independent_chart_levels.py')
        Run-Tests 'windows-crlf-provenance' @('tests/test_isolated_cache_replay.py','tests/test_linked_derivation.py','tests/test_isolated_rollover_check.py','tests/test_isolated_feature_build.py')
        # Skip only after independently confirming complete hosted suite at candidate tree.
        if (-not $HostedFullVerified) { Run-Tests 'full-regression' @() }
        & git status --porcelain | Set-Content -Encoding UTF8 (Join-Path $Evidence 'final-status.txt')
    } finally { Pop-Location }
} catch { $Failure=$_.Exception.Message; Write-Warning $Failure }
finally {
    $ExpectedGroups=if ($HostedFullVerified) {2} else {3}
    $Ok=($null -eq $Failure -and $Rows.Count -eq $ExpectedGroups -and @($Rows | Where-Object {$_.exit_code -ne 0}).Count -eq 0)
    @{candidate_sha=$Sha;issue=53;pr=54;checks=@($Rows.ToArray());setup_error=$Failure;local_checks_passed=$Ok;hosted_full_skip_requested=[bool]$HostedFullVerified;acceptance='HOLD pending review and owner decisions'} | ConvertTo-Json -Depth 8 | Set-Content -Encoding UTF8 (Join-Path $Evidence 'B02_Results.json')
    Copy-Item -LiteralPath $PSCommandPath -Destination (Join-Path $Evidence 'runner.ps1')
    $Zip=Join-Path $Root 'B02-results.zip'
    Compress-Archive -Path (Join-Path $Evidence '*') -DestinationPath $Zip -Force
    Write-Host "Review for sensitive data before sharing: $Zip"
}
if (-not $Ok) { exit 1 }; exit 0
