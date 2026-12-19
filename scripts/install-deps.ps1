#Requires -Version 5.1
<#
.SYNOPSIS
    Installs backend Python dependencies and frontend Node dependencies.

.DESCRIPTION
    The Python virtual environment must already exist (create it manually or use optional setup.ps1).
    `npm install` is invoked in the frontend directory. No global installs
    are performed.
#>

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot

# --- Backend -------------------------------------------------------------
$venvPython = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    throw "Python virtual environment not found at $venvPython. Create backend\.venv and install the backend dependencies manually, or use optional setup.ps1."
}

Write-Host "Upgrading pip..."
& $venvPython -m pip install --upgrade pip

Write-Host "Installing backend dependencies..."
Push-Location (Join-Path $RepoRoot "backend")
try {
    & $venvPython -m pip install -r requirements.txt
} finally {
    Pop-Location
}

# --- Frontend ------------------------------------------------------------
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    throw "Node.js / npm is not on PATH. Install Node.js 20+ and re-run."
}

Write-Host "Installing frontend dependencies..."
Push-Location (Join-Path $RepoRoot "frontend")
try {
    npm install
} finally {
    Pop-Location
}

Write-Host "Dependencies installed."