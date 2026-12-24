$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Missing Python environment. Follow backend/README.md to prepare backend\.venv.'
}
$launcher = Join-Path $PSScriptRoot 'backend\local_launcher.py'
& $python $launcher check
exit $LASTEXITCODE
