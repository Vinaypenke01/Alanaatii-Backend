$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonExe = Join-Path $repoRoot "venv\Scripts\python.exe"

function Write-Step($message) {
    Write-Host ""
    Write-Host "==> $message" -ForegroundColor Cyan
}

if (-not (Test-Path $pythonExe)) {
    Write-Error "Python executable not found at '$pythonExe'. Recreate the virtual environment first."
}

Write-Step "Using backend interpreter"
& $pythonExe --version

Write-Step "Running Django system check"
& $pythonExe (Join-Path $repoRoot "manage.py") check

Write-Step "Running migration plan check"
& $pythonExe (Join-Path $repoRoot "manage.py") migrate --plan

Write-Step "Smoke check completed"
Write-Host "Backend validation commands succeeded." -ForegroundColor Green
