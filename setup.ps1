# One-time setup on Windows: virtual environment, packages, database from the bundled snapshot.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m gs_etf.cli init
Write-Host "Done. Run .\run_app.bat to open the dashboard, or .\refresh.ps1 to pull live data first."
