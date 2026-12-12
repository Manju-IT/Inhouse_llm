#Requires -Version 5.1
<#
.SYNOPSIS
    Starts the PersonalOS AI frontend in Vite development mode.

.DESCRIPTION
    Records this PowerShell process ID under scripts\.tmp\frontend.pid so
    stop-all.ps1 can find it. Runs Vite in the foreground so its log output
    is visible.
#>

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$PidDir = Join-Path $PSScriptRoot ".tmp"
$PidFile = Join-Path $PidDir "frontend.pid"

if (-not (Test-Path $PidDir)) {
    New-Item -ItemType Directory -Path $PidDir | Out-Null
}

if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    throw "Node.js / npm is not on PATH. Install Node.js 20+ and re-run."
}

$PID | Out-File -FilePath $PidFile -Encoding ASCII -NoNewline

Write-Host "PersonalOS AI frontend"
Write-Host "  url:       http://127.0.0.1:5173"
Write-Host "  pid file:  $PidFile"
Write-Host "  stop:      press Ctrl+C, or run scripts\stop-all.ps1"
Write-Host ""

try {
    Push-Location (Join-Path $RepoRoot "frontend")
    try {
        npm run dev
    } finally {
        Pop-Location
    }
} finally {
    Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
    Write-Host "Frontend stopped."
}