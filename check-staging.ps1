$ErrorActionPreference = 'Stop'
$distro = 'Ubuntu-24.04'
$envFile = '/root/morphix-staging/staging.env'

Write-Host '=== Morphix AI Staging Preflight Check ===' -ForegroundColor Cyan

# 1. Check .wslconfig
$wslCfg = Join-Path $env:USERPROFILE '.wslconfig'
if (Test-Path -LiteralPath $wslCfg -PathType Leaf) {
    $cfgText = Get-Content -LiteralPath $wslCfg -Raw
    if ($cfgText -match 'memory\s*=\s*(\S+)') {
        Write-Host "[OK] .wslconfig memory limit: $($Matches[1])" -ForegroundColor Green
    } else {
        Write-Host "[WARN] .wslconfig exists without explicit memory= cap" -ForegroundColor Yellow
    }
} else {
    Write-Host "[WARN] Missing $wslCfg (recommended 4GB WSL cap)" -ForegroundColor Yellow
}

# 2. Check WSL distro and Docker Engine / Compose
$wslCheck = wsl -d $distro -- bash -lc "set -e; docker --version; docker compose version; docker info --format '{{.ServerVersion}}'" 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "[FAIL] WSL Docker Engine unavailable in $distro" -ForegroundColor Red
    Write-Host $wslCheck
    exit 1
}
$wslLines = @($wslCheck | Where-Object { $_ -and $_.Trim() -ne '' })
Write-Host "[OK] $($wslLines[0])" -ForegroundColor Green
Write-Host "[OK] $($wslLines[1])" -ForegroundColor Green

# 3. Check private staging env & TLS certs (outside git checkout)
$secretCheck = wsl -d $distro -u root -- bash -lc "test -f $envFile && test -f /root/morphix-staging/pg-certs/ca.crt && test -f /root/morphix-staging/pg-certs/server.crt && test -f /root/morphix-staging/nginx-certs/staging.crt && echo OK" 2>&1
if ($secretCheck -match 'OK') {
    Write-Host "[OK] Private staging secrets & CA/TLS certs present in /root/morphix-staging/" -ForegroundColor Green
} else {
    Write-Host "[WARN] Staging secrets or CA certs incomplete in /root/morphix-staging/" -ForegroundColor Yellow
}

# 4. Check staging ports & running Morphix containers
$busy = @()
foreach ($p in @(8443, 5432, 6379, 9000)) {
    $conns = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue
    if ($conns) { $busy += $p }
}
if ($busy.Count -gt 0) {
    Write-Host "[INFO] Listening staging/hybrid ports: $($busy -join ', ')" -ForegroundColor Cyan
} else {
    Write-Host "[OK] Staging ports (8443, 5432, 6379, 9000) are currently free" -ForegroundColor Green
}

$psOut = wsl -d $distro -u root -- docker ps --filter "label=com.docker.compose.project=morphix-staging" --format "table {{.Names}}\t{{.Status}}"
if ($LASTEXITCODE -ne 0) { throw "Could not determine Morphix staging status." }
if ($psOut -and ($psOut | Measure-Object -Line).Lines -gt 1) {
    Write-Host "`nActive Morphix staging containers:" -ForegroundColor Cyan
    $psOut | ForEach-Object { Write-Host "  $_" }
} else {
    Write-Host "[INFO] Morphix staging stack is currently stopped." -ForegroundColor Gray
}
exit 0
