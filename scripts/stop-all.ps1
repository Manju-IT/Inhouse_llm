#Requires -Version 5.1
<#
.SYNOPSIS
    Stops the backend and frontend processes started by run-all.ps1.

.DESCRIPTION
    Reads PIDs recorded by run-backend.ps1 and run-frontend.ps1 under
    scripts\.tmp\, terminates each process tree with taskkill /T /F, and
    removes the corresponding PID files. Stale PID files (whose processes
    are already gone) are cleaned up without error.
#>

$ErrorActionPreference = "Continue"

$PidDir = Join-Path $PSScriptRoot ".tmp"

function Stop-ServicePid {
    param([string]$Name)

    $pidFile = Join-Path $PidDir "$Name.pid"
    if (-not (Test-Path $pidFile)) {
        Write-Host "$Name`: not running (no PID file)."
        return
    }

    $raw = Get-Content -Path $pidFile -Raw -ErrorAction SilentlyContinue
    $procId = if ($null -ne $raw) { $raw.Trim() } else { "" }

    if (-not $procId) {
        Write-Host "$Name`: empty PID file; removing."
        Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue
        return
    }

    $numericId = 0
    if (-not [int]::TryParse($procId, [ref]$numericId)) {
        Write-Host "$Name`: invalid PID '$procId' in file; removing."
        Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue
        return
    }

    $alive = Get-Process -Id $numericId -ErrorAction SilentlyContinue
    if ($null -eq $alive) {
        Write-Host "$Name`: process $numericId not running; removing stale PID file."
        Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue
        return
    }

    Write-Host "$Name`: stopping process tree rooted at $numericId..."
    & taskkill.exe /PID $numericId /T /F 2>&1 | ForEach-Object { Write-Verbose $_ }
    Start-Sleep -Milliseconds 300
    Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue
    Write-Host "$Name`: stopped."
}

Stop-ServicePid -Name "companion"
Stop-ServicePid -Name "frontend"
Stop-ServicePid -Name "backend"

Write-Host ""
Write-Host "All PersonalOS AI services stopped."