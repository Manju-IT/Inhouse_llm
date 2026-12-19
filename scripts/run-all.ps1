#Requires -Version 5.1
<#
.SYNOPSIS
    Starts the backend and frontend; optionally starts the desktop companion.

.DESCRIPTION
    Use -WithCompanion to start the native desktop companion as well.
    This window exits after launching the services. Use scripts\stop-all.ps1
    to stop them.
#>

param([switch]$WithCompanion)

$ErrorActionPreference = "Stop"

$ScriptsDir = $PSScriptRoot

Write-Host "Starting backend in a new window..."
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-ExecutionPolicy", "Bypass",
    "-File", ('"{0}"' -f (Join-Path $ScriptsDir "run-backend.ps1"))
)

Start-Sleep -Seconds 3

Write-Host "Starting frontend in a new window..."
Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-ExecutionPolicy", "Bypass",
    "-File", ('"{0}"' -f (Join-Path $ScriptsDir "run-frontend.ps1"))
)

if ($WithCompanion) {
    Write-Host "Starting the native desktop companion..."
    Start-Process powershell -ArgumentList @(
        "-NoProfile",
        "-ExecutionPolicy", "Bypass",
        "-File", ('"{0}"' -f (Join-Path $ScriptsDir "run-companion.ps1"))
    )
}

Write-Host ""
Write-Host "PersonalOS AI services are starting."
Write-Host "  Frontend:  http://127.0.0.1:5173"
Write-Host "  Backend:   http://127.0.0.1:8765"
Write-Host "  API docs:  http://127.0.0.1:8765/docs"
Write-Host ""
Write-Host "To stop the services, run: scripts\stop-all.ps1"