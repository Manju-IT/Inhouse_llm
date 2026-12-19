#Requires -Version 5.1
<#
.SYNOPSIS
    Applies all pending Alembic migrations to the PersonalOS AI database.

.DESCRIPTION
    Idempotent: running when the database is already at head is a no-op.
    The database file path is resolved by the backend configuration so
    running this script and starting the backend always target the same
    database.
#>

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"

if (-not (Test-Path $venvPython)) {
    throw "Python virtual environment not found. Create backend\.venv and install the backend dependencies manually, or use optional setup.ps1."
}

Write-Host "Applying database migrations..."
Push-Location (Join-Path $RepoRoot "backend")
try {
    & $venvPython -m alembic upgrade head
} finally {
    Pop-Location
}

Write-Host "Migrations applied."