$ErrorActionPreference = 'Stop'
$distro = 'Ubuntu-24.04'
$deployDir = Join-Path $PSScriptRoot 'deploy'
$envFile = '/root/morphix-staging/staging.env'

Write-Host '=== Stopping Morphix AI Private Staging Stack ===' -ForegroundColor Cyan
$cmd = "if [ -f $envFile ]; then docker compose -p morphix-staging --env-file $envFile -f docker-compose.yml -f docker-compose.hybrid.yml down --remove-orphans; else docker compose -p morphix-staging -f docker-compose.yml -f docker-compose.hybrid.yml down --remove-orphans; fi"
wsl -d $distro -u root --cd $deployDir -- bash -lc $cmd
if ($LASTEXITCODE -ne 0) {
    throw "Failed to stop Morphix staging containers (exit $LASTEXITCODE)"
}
Write-Host '[OK] Morphix staging containers stopped safely (persistent volumes preserved).' -ForegroundColor Green
exit 0
