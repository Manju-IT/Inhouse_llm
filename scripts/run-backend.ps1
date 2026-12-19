#Requires -Version 5.1
<#
.SYNOPSIS
    Starts the PersonalOS AI backend using uvicorn.

.DESCRIPTION
    Reads PERSONALOS_HOST and PERSONALOS_PORT from backend\.env (falling
    back to the defaults 127.0.0.1 and 8765). Records this PowerShell
    process ID under scripts\.tmp\backend.pid so stop-all.ps1 can find it.
    Runs uvicorn in the foreground so log output is visible.
#>

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$PidDir = Join-Path $PSScriptRoot ".tmp"
$PidFile = Join-Path $PidDir "backend.pid"

if (-not (Test-Path $PidDir)) {
    New-Item -ItemType Directory -Path $PidDir | Out-Null
}

$venvPython = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    throw "Python virtual environment not found. Create backend\.venv and install the backend dependencies manually, or use optional setup.ps1."
}

# --- Read host and port from backend\.env if present ---------------------
$BackendHost = "127.0.0.1"
$BackendPort = "8765"
$envFile = Join-Path $RepoRoot "backend\.env"
if (Test-Path $envFile) {
    Get-Content $envFile | ForEach-Object {
        if ($_ -match '^\s*PERSONALOS_HOST\s*=\s*(.+?)\s*$') { $BackendHost = $Matches[1] }
        if ($_ -match '^\s*PERSONALOS_PORT\s*=\s*(.+?)\s*$') { $BackendPort = $Matches[1] }
    }
}

# An older backend must not silently occupy the configured port.
$listener = Get-NetTCPConnection -State Listen -LocalPort ([int]$BackendPort) -ErrorAction SilentlyContinue
if ($listener) {
    $owners = ($listener | Select-Object -ExpandProperty OwningProcess -Unique) -join ", "
    throw "Port $BackendPort is already listening (PID $owners). Stop the existing PersonalOS backend with Ctrl+C before restarting. No process was terminated."
}

# --- Record PID for stop-all.ps1 ----------------------------------------
$PID | Out-File -FilePath $PidFile -Encoding ASCII -NoNewline

Write-Host "PersonalOS AI backend"
Write-Host "  url:       http://${BackendHost}:${BackendPort}"
Write-Host "  docs:      http://${BackendHost}:${BackendPort}/docs"
Write-Host "  pid file:  $PidFile"
Write-Host "  stop:      press Ctrl+C, or run scripts\stop-all.ps1"
Write-Host ""

try {
    Push-Location (Join-Path $RepoRoot "backend")
    try {
        & $venvPython -m uvicorn app.main:app --host $BackendHost --port $BackendPort --log-level info
    } finally {
        Pop-Location
    }
} finally {
    Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
    Write-Host "Backend stopped."
}