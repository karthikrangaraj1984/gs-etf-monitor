# Pull live assets, fees, month-end prices and top holdings for every fund (needs internet access).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
.\.venv\Scripts\python.exe -m gs_etf.cli refresh @args
