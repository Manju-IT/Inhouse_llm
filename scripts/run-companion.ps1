#Requires -Version 5.1
# Run in the logged-in desktop session, as a normal (non-admin) user.
param([int]$Port = 0)
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Create backend\.venv and install the backend dependencies manually, or use optional setup.ps1." }
if ($Port -eq 0) {
    $Port = 8765
    $envFile = Join-Path $RepoRoot "backend\.env"
    if (Test-Path $envFile) {
        Get-Content $envFile | ForEach-Object {
            if ($_ -match '^\s*PERSONALOS_PORT\s*=\s*(\d+)\s*$') { $Port = [int]$Matches[1] }
        }
    }
}
if ($Port -lt 1 -or $Port -gt 65535) { throw "Invalid backend port." }
& $python -c "import tkinter"
if ($LASTEXITCODE -ne 0) { throw "Tkinter unavailable. Install the Tcl/Tk option of standard Windows Python, then retry." }
$PidDir = Join-Path $PSScriptRoot ".tmp"
$PidFile = Join-Path $PidDir "companion.pid"
if (-not (Test-Path $PidDir)) { New-Item -ItemType Directory -Path $PidDir | Out-Null }
if (Test-Path $PidFile) {
    $existingId = 0
    $existing = (Get-Content $PidFile -Raw).Trim()
    if ([int]::TryParse($existing, [ref]$existingId) -and (Get-Process -Id $existingId -ErrorAction SilentlyContinue)) {
        throw "A companion launcher may already be running. Close it before starting another copy."
    }
}
$PID | Out-File -FilePath $PidFile -Encoding ASCII -NoNewline
try {
    Push-Location (Join-Path $RepoRoot "backend")
    try {
        & $python -m app.desktop.companion --base-url "http://127.0.0.1:$Port"
        if ($LASTEXITCODE -ne 0) { throw "Companion exited with code $LASTEXITCODE" }
    } finally { Pop-Location }
} finally {
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
}
