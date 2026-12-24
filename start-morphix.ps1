param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Missing Python environment. Follow backend/README.md to prepare backend\.venv.'
}
$launcher = Join-Path $PSScriptRoot 'backend\local_launcher.py'
$options = @()
if ($NoBrowser) { $options += "--no-browser" }
& $python $launcher start @options
exit $LASTEXITCODE
