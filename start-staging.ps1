param(
    [switch]$Hybrid,
    [switch]$Build
)
$ErrorActionPreference = 'Stop'
$distro = 'Ubuntu-24.04'
$deployDir = Join-Path $PSScriptRoot 'deploy'
$envFile = '/root/morphix-staging/staging.env'

Write-Host '=== Starting Morphix AI Private Staging Stack ===' -ForegroundColor Cyan

# Ensure Docker daemon is running inside Ubuntu-24.04
wsl -d $distro -u root -- bash -lc "service docker status >/dev/null 2>&1 || service docker start"
if ($LASTEXITCODE -ne 0) { throw "Failed to start Docker daemon in WSL $distro" }

# Verify private staging env exists outside git checkout
$hasEnv = wsl -d $distro -u root -- bash -lc "test -f $envFile && echo YES || echo NO"
if ($hasEnv.Trim() -ne 'YES') {
    throw "Missing private staging env at $envFile. Provision secrets in /root/morphix-staging/ first."
}

$composeFiles = "-f docker-compose.yml"
if ($Hybrid) {
    $composeFiles = "-f docker-compose.yml -f docker-compose.hybrid.yml"
    Write-Host "[INFO] Hybrid mode enabled: binding PostgreSQL/Valkey/S3 strictly to 127.0.0.1" -ForegroundColor Yellow
}
$buildFlag = if ($Build) { "--build" } else { "" }

$cmd = "docker compose -p morphix-staging --env-file $envFile $composeFiles up -d $buildFlag --wait --wait-timeout 90"
wsl -d $distro -u root --cd $deployDir -- bash -lc $cmd
if ($LASTEXITCODE -ne 0) {
    throw "Docker Compose staging startup failed (exit $LASTEXITCODE)"
}

# Verify public HTTPS gateway & fail-closed public AI gate
$healthRaw = wsl -d $distro -u root -- bash -lc "curl -skf https://127.0.0.1:8443/api/v1/health"
if ($LASTEXITCODE -ne 0) {
    throw "HTTPS staging health check failed at https://127.0.0.1:8443/api/v1/health"
}
Write-Host "[OK] Staging HTTPS gateway healthy: $healthRaw" -ForegroundColor Green
if ($healthRaw -match '"ai_available"\s*:\s*true') {
    Write-Host "[WARN] Public AI reported enabled; verify owner release authorization!" -ForegroundColor Yellow
} else {
    Write-Host "[OK] Public AI processing confirmed fail-closed (ai_available=false)" -ForegroundColor Green
}
Write-Host "Staging URL (private loopback): https://127.0.0.1:8443" -ForegroundColor Cyan
exit 0
