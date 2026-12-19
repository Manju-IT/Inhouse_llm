#Requires -Version 5.1
# Tests the installed local OCR engine on a synthetic image only.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { throw "Run scripts\setup.ps1 first or create the backend .venv." }
Push-Location (Join-Path $Root "backend")
try {
    & $Python -m app.desktop.ocr_probe
    if ($LASTEXITCODE -ne 0) {
        throw "OCR probe failed. Install Tesseract and English language data, or verify the configured executable and language."
    }
} finally {
    Pop-Location
}
