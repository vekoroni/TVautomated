# S8 data-only background refresh (ACK 28 Nov 2026: board and operating cycle only; no model, no budget).
# Task Scheduler wakes this every 15 minutes on weekdays; the Python runner decides by the ET slots in
# config/macro_data_refresh_v1.json (09:45, 14:30, 17:15 ET = 14:45, 19:30, 22:15 UK in winter) and runs
# each slot once. Outside a slot it exits 0 at once. Exit 2 = degraded (named in the log), 3 = deferred.
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$logDir = Join-Path $PSScriptRoot 'logs/scheduled'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$logFile = Join-Path $logDir ('macro_data_refresh_' + (Get-Date -Format 'yyyyMMdd') + '.log')
& (Join-Path $PSScriptRoot 'venv/Scripts/python.exe') -B (Join-Path $PSScriptRoot 'scripts/refresh_measured_data.py') --execute 2>&1 | ForEach-Object { $_.ToString() } | Out-File -LiteralPath $logFile -Append -Encoding utf8
exit $LASTEXITCODE
