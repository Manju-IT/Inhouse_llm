#Requires -Version 5.1
<#
.SYNOPSIS
    One-time bootstrap for PersonalOS AI: creates the Python virtual
    environment, seeds local .env files from templates, installs all
    dependencies, and applies database migrations.

.DESCRIPTION
    Safe to re-run. Existing files, virtual environments and databases are
    preserved. All paths are resolved relative to the repository root so
    this script does not depend on the caller's working directory.
#>

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
Write-Host "PersonalOS AI setup"
Write-Host "Repository root: $RepoRoot"
Write-Host ""

# --- 1. Python virtual environment ---------------------------------------
$venvDir = Join-Path $RepoRoot "backend\.venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"

if (-not (Test-Path $venvPython)) {
    Write-Host "Creating Python virtual environment at backend\.venv"
    Push-Location (Join-Path $RepoRoot "backend")
    try {
        python -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw "Virtual environment creation failed." }
    } finally {
        Pop-Location
    }
} else {
    Write-Host "Python virtual environment already exists."
}

# --- 2. Seed backend .env ------------------------------------------------
$backendEnv = Join-Path $RepoRoot "backend\.env"
$backendEnvTemplate = Join-Path $RepoRoot "backend\.env.example"
if (-not (Test-Path $backendEnv)) {
    if (Test-Path $backendEnvTemplate) {
        Copy-Item $backendEnvTemplate $backendEnv
        Write-Host "Created backend\.env from template."
    } else {
        Write-Warning "backend\.env.example is missing; skipping .env creation."
    }
} else {
    Write-Host "backend\.env already exists; leaving untouched."
}

# --- 3. Seed frontend .env -----------------------------------------------
$frontendEnv = Join-Path $RepoRoot "frontend\.env"
$frontendEnvTemplate = Join-Path $RepoRoot "frontend\.env.example"
if (-not (Test-Path $frontendEnv)) {
    if (Test-Path $frontendEnvTemplate) {
        Copy-Item $frontendEnvTemplate $frontendEnv
        Write-Host "Created frontend\.env from template."
    }
} else {
    Write-Host "frontend\.env already exists; leaving untouched."
}

# --- 4. Install dependencies ---------------------------------------------
Push-Location (Join-Path $RepoRoot "backend")
try {
    & $venvPython -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "Backend dependency installation failed." }
} finally { Pop-Location }
Push-Location (Join-Path $RepoRoot "frontend")
try {
    npm install
    if ($LASTEXITCODE -ne 0) { throw "Frontend dependency installation failed." }
} finally { Pop-Location }

# --- 5. Apply database migrations ----------------------------------------
Push-Location (Join-Path $RepoRoot "backend")
try {
    & $venvPython -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw "Database migration failed." }
} finally { Pop-Location }

Write-Host ""
Write-Host "Setup complete."
Write-Host ""
Write-Host "Next steps:"
Write-Host "  1. Review backend\.env (approved roots, model, ports)."
Write-Host "  2. Start the backend and frontend separately (README.md), or use the optional run-all.ps1."
Write-Host "  3. Open http://127.0.0.1:5173 in your browser."
