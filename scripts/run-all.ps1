#Requires -Version 5.1
<#
.SYNOPSIS
    Starts the backend and frontend in separate PowerShell windows.

.DESCRIPTION
    Opens two new PowerShell windows, each running one of the per-service
    scripts. This window exits after both windows are launched; closing
    it does not stop the services. Use scripts\stop-all.ps1 to stop both.
#>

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

Write-Host ""
Write-Host "PersonalOS AI services are starting."
Write-Host "  Frontend:  http://127.0.0.1:5173"
Write-Host "  Backend:   http://127.0.0.1:8765"
Write-Host "  API docs:  http://127.0.0.1:8765/docs"
Write-Host ""
Write-Host "To stop both, run: scripts\stop-all.ps1"