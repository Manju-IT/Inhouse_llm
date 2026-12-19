#Requires -Version 5.1
<#
.SYNOPSIS
    Open a harmless local test window for Phase 8D visual click acceptance.
.DESCRIPTION
    This does not use network services, touch files, or perform OS actions.
    The button only increments its own visible click counter.
#>
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Backend virtual environment missing. Create backend\.venv and install the backend dependencies manually, or use optional setup.ps1."
}
Push-Location (Join-Path $root "backend")
try {
    & $python -m app.desktop.visual_fixture
} finally {
    Pop-Location
}
