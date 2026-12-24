<#
.SYNOPSIS
  Morphix AI — Reproducible Local CI & Release Validation Pipeline (Phase 3.7).

.DESCRIPTION
  Runs separated verification modes without requiring remote CI:
    -Mode Local    : Preflight, Ruff, pip check, pytest, Vite build, SBOM validation
    -Mode Staging  : Local + staging preflight, Dockerfile @sha256 pinning & compose validation
    -Mode Security : Local + live pip-audit, npm audit --omit=dev, secret/config scan, optional -RunTrivy
    -Mode Release  : All Local + Staging + Security + 14-gate non-circular lifecycle & G01-G13 evidence snapshot

  Explicitly records skipped/unexecuted optional checks (Trivy live scan, live distributed drill,
  hybrid GPU benchmark, browser E2E) and NEVER equates a passing local CI run with public release approval.
#>
param(
    [ValidateSet('Local', 'Staging', 'Security', 'Release')]
    [string]$Mode = 'Release',
    [switch]$SkipPytest,
    [switch]$IncludeStaging,
    [switch]$RunTrivy,
    [switch]$IncludeBrowser,
    [string]$ReportPath = (Join-Path $env:TEMP 'morphix-ci\verify-release-report.json')
)

$ErrorActionPreference = 'Continue'
$root = $PSScriptRoot
$py = Join-Path $root 'backend\.venv\Scripts\python.exe'
$ruff = Join-Path $root 'backend\.venv\Scripts\ruff.exe'
$pipAudit = Join-Path $env:TEMP 'morphix-pip-audit-venv\Scripts\pip-audit.exe'
$trivyRef = 'aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36'

$results = @()
$mandatoryFailed = 0
$startAll = Get-Date

function Add-Skipped {
    param([string]$Name, [string]$Reason)
    Write-Host "`n[$Name] SKIPPED ($Reason)" -ForegroundColor Yellow
    $script:results += [ordered]@{
        name        = $Name
        mandatory   = $false
        status      = 'SKIPPED'
        exit_code   = 0
        elapsed_sec = 0.0
        tail        = $Reason
    }
}

function Invoke-Step {
    param(
        [string]$Name,
        [bool]$Mandatory,
        [scriptblock]$Action
    )
    Write-Host "`n[$Name] Running..." -ForegroundColor Cyan
    $t0 = Get-Date
    $output = ""
    $code = 0
    try {
        $raw = & $Action 2>&1
        $code = $LASTEXITCODE
        if ($null -eq $code) { $code = 0 }
        $output = ($raw | Out-String).Trim()
    } catch {
        $code = 1
        $output = $_.Exception.Message
    }
    $elapsed = [math]::Round(((Get-Date) - $t0).TotalSeconds, 2)
    $status = if ($code -eq 0) { 'PASS' } else { 'FAIL' }
    if ($status -eq 'PASS') {
        Write-Host "[$Name] PASS (${elapsed}s)" -ForegroundColor Green
    } else {
        Write-Host "[$Name] FAIL (exit $code, ${elapsed}s)" -ForegroundColor Red
        if ($Mandatory) { $script:mandatoryFailed++ }
    }
    $script:results += [ordered]@{
        name        = $Name
        mandatory   = $Mandatory
        status      = $status
        exit_code   = $code
        elapsed_sec = $elapsed
        tail        = ($output -split "`r?`n" | Select-Object -Last 6) -join "`n"
    }
}

# --- LOCAL CORE CHECKS ---
Invoke-Step -Name 'system_preflight' -Mandatory $true -Action {
    & (Join-Path $root 'check-system.ps1')
}

Invoke-Step -Name 'ruff_lint' -Mandatory $true -Action {
    Push-Location (Join-Path $root 'backend')
    try { & $ruff check . } finally { Pop-Location }
}

Invoke-Step -Name 'pip_check' -Mandatory $true -Action {
    & $py -m pip check
}

if (-not $SkipPytest) {
    Invoke-Step -Name 'backend_pytest' -Mandatory $true -Action {
        Push-Location (Join-Path $root 'backend')
        try { & $py -m pytest -q -p no:cacheprovider } finally { Pop-Location }
    }
} else {
    Add-Skipped -Name 'backend_pytest' -Reason 'Skipped via -SkipPytest'
}

Invoke-Step -Name 'vite_production_build' -Mandatory $true -Action {
    Push-Location $root
    try { npm.cmd run build } finally { Pop-Location }
}

Invoke-Step -Name 'sbom_artifacts_valid' -Mandatory $true -Action {
    Push-Location $root
    try {
        & $py -c "import json; a=json.loads(open('docs/SBOM.json', encoding='utf-8').read()); b=json.loads(open('docs/STAGING_SBOM.json', encoding='utf-8').read()); assert a['bomFormat']=='CycloneDX' and len(a['components'])>=140; assert b['bomFormat']=='CycloneDX' and len(b['components'])>=300; print('SBOM=' + str(len(a['components'])) + ' STAGING_SBOM=' + str(len(b['components'])))"
    } finally { Pop-Location }
}

# --- SECURITY MODE CHECKS ---
if ($Mode -in @('Security', 'Release')) {
    Invoke-Step -Name 'pip_audit_live' -Mandatory $false -Action {
        if (-not (Test-Path $pipAudit)) {
            Write-Output "SKIPPED: pip-audit helper venv not found at $pipAudit"
            $global:LASTEXITCODE = 0
            return
        }
        & $pipAudit -r (Join-Path $root 'backend\requirements.txt') --no-deps --disable-pip --progress-spinner off
        if ($LASTEXITCODE -ne 0) { return }
        & $pipAudit -r (Join-Path $root 'backend\requirements-staging.txt') --no-deps --disable-pip --progress-spinner off
    }

    Invoke-Step -Name 'npm_audit_prod' -Mandatory $true -Action {
        Push-Location $root
        try { npm.cmd audit --omit=dev } finally { Pop-Location }
    }

    Invoke-Step -Name 'supply_chain_and_secret_scan' -Mandatory $true -Action {
        Push-Location (Join-Path $root 'backend')
        try { & $py -m pytest -q -p no:cacheprovider tests/test_phase35.py -k supply_chain } finally { Pop-Location }
    }

    if ($RunTrivy) {
        Invoke-Step -Name 'trivy_container_scan_live' -Mandatory $true -Action {
            # Phase 3.7: Authoritative 5-image scan (backend, frontend, postgres, valkey, AND s3)
            # + copied-library SHA-256 / dpkg-status / SBOM reconciliation.
            # Fails loudly if ANY staging image is omitted, if CRITICAL > 0, if fixable HIGH > 0,
            # or if any copied library is untracked, missing version, hash-mismatched, or carries unresolved HIGH/CRIT.
            & $py (Join-Path $root 'backend\container_scan.py') --out-dir (Join-Path $env:TEMP 'morphix-ci\trivy') --fail-on-fixable-high --reconcile-copied-libs --sbom-path (Join-Path $root 'docs\STAGING_SBOM.json')
        }
    } else {
        Add-Skipped -Name 'trivy_container_scan_live' -Reason 'Pass -RunTrivy to execute live 5-image Trivy container scan'
    }
}

# --- STAGING MODE CHECKS ---
if ($IncludeStaging -or $Mode -in @('Staging', 'Release')) {
    Invoke-Step -Name 'staging_preflight' -Mandatory $true -Action {
        & (Join-Path $root 'check-staging.ps1')
    }
}

# --- RELEASE ELIGIBILITY MODE CHECKS ---
if ($Mode -eq 'Release') {
    Invoke-Step -Name 'release_gate_lifecycle' -Mandatory $true -Action {
        Push-Location (Join-Path $root 'backend')
        try {
            & $py -c "import json; from app.release_gates import load_release_gate_registry, summarize_release_gates; r=load_release_gate_registry(); print(json.dumps(summarize_release_gates(r)))"
        } finally { Pop-Location }
    }
}

# Explicitly note non-automated heavy checks unless invoked
if ($IncludeBrowser) {
    Invoke-Step -Name 'browser_e2e' -Mandatory $true -Action {
        # Python with Playwright drives Edge. The launcher uses backend/.venv.
        $previousLocal = $env:LOCALAPPDATA
        $previousStorage = $env:MORPHIX_STORAGE
        $previousPublic = $env:MORPHIX_PUBLIC_AI_ENABLED
        try {
            $env:LOCALAPPDATA = Join-Path $env:TEMP ("morphix-edge-" + [guid]::NewGuid())
            $env:MORPHIX_STORAGE = Join-Path $env:LOCALAPPDATA 'MorphixAI\storage\verification\phase28\ui-data'
            $env:MORPHIX_PUBLIC_AI_ENABLED = 'false'
            Write-Host "Synthetic Edge evidence in $env:LOCALAPPDATA"
            & python.exe -X utf8 (Join-Path $root 'backend\verify_phase28.py')
            if ($LASTEXITCODE -ne 0) { throw "Edge test failed ($LASTEXITCODE)" }
            & $py (Join-Path $root 'backend\verify_phase27_media.py') --phase28 browser
            if ($LASTEXITCODE -ne 0) { throw "Downloaded media validation failed ($LASTEXITCODE)" }
        } finally {
            $env:LOCALAPPDATA = $previousLocal
            $env:MORPHIX_STORAGE = $previousStorage
            $env:MORPHIX_PUBLIC_AI_ENABLED = $previousPublic
        }
    }
} else {
    Add-Skipped -Name 'browser_e2e' -Reason 'Use -IncludeBrowser with Edge and Playwright installed'
}
Add-Skipped -Name 'distributed_backup_drill' -Reason 'Executed via drill_distributed_backup_p34.py against isolated staging'
Add-Skipped -Name 'hybrid_gpu_verification' -Reason 'Executed separately on native Windows RTX 2050 DirectML worker'

$totalSec = [math]::Round(((Get-Date) - $startAll).TotalSeconds, 2)
$gateSummaryJson = & $py -c "import sys, json; sys.path.insert(0, r'$root\backend'); from app.release_gates import load_release_gate_registry, summarize_release_gates; print(json.dumps(summarize_release_gates(load_release_gate_registry())))" 2>$null
$gateSummary = if ($gateSummaryJson) { $gateSummaryJson | ConvertFrom-Json } else { $null }

$report = [ordered]@{
    pipeline            = 'morphix-verify-release-v2'
    mode                = $Mode
    timestamp_utc       = (Get-Date).ToUniversalTime().ToString('o')
    elapsed_sec         = $totalSec
    mandatory_failures  = $mandatoryFailed
    ci_status           = if ($mandatoryFailed -eq 0) { 'PASS' } else { 'FAIL' }
    public_release_note = 'Passing local CI NEVER implies public release approval; check release_gate_status.'
    release_gate_status = $gateSummary
    steps               = $results
}

$outDir = Split-Path -Parent $ReportPath
if ($outDir -and -not (Test-Path $outDir)) { New-Item -ItemType Directory -Force -Path $outDir | Out-Null }
$report | ConvertTo-Json -Depth 6 | Set-Content -Path $ReportPath -Encoding UTF8

Write-Host "`n=== Morphix AI Local CI Summary (Mode: $Mode) ===" -ForegroundColor White
Write-Host ("CI Status          : " + $report.ci_status + " (mandatory_failures=$mandatoryFailed, elapsed=${totalSec}s)") -ForegroundColor $(if ($mandatoryFailed -eq 0) { 'Green' } else { 'Red' })
if ($gateSummary) {
    $c = $gateSummary.counts
    Write-Host ("Lifecycle State    : " + $gateSummary.lifecycle_state + " (ready_for_owner_auth=" + $gateSummary.ready_for_owner_authorization + ")") -ForegroundColor Yellow
    Write-Host ("Public Release Gate: " + $gateSummary.overall_release_status + " (PASSED=$($c.PASSED), PARTIAL=$($c.PARTIAL), BLOCKED=$($c.BLOCKED), NOT VERIFIED=$($c.'NOT VERIFIED'))") -ForegroundColor Yellow
    Write-Host ("Evidence Snapshot  : " + $gateSummary.evidence_snapshot_sha256) -ForegroundColor Cyan
}
Write-Host ("Machine Report     : " + $ReportPath) -ForegroundColor Cyan

if ($mandatoryFailed -gt 0) { exit 1 }
exit 0
