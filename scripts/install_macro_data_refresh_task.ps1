# S8.5: register the data-only background refresh as its own Windows task, created DISABLED.
# ACK enables it (Task Scheduler, or: Enable-ScheduledTask -TaskName AVSHUNTER_MacroDataRefresh).
# Run from the live checkout after the S8 files are merged there. Read the plan first:
#   venv\Scripts\python.exe scripts\refresh_measured_data.py --plan-only
param([string]$RepoRoot = (Split-Path -Parent $PSScriptRoot))
$ErrorActionPreference = 'Stop'
$taskName = 'AVSHUNTER_MacroDataRefresh'
$runner = Join-Path $RepoRoot 'Run-MacroDataRefresh.ps1'
if (-not (Test-Path -LiteralPath $runner)) { throw "Runner not found: $runner (merge the S8 files into this checkout first)" }
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -WorkingDirectory $RepoRoot `
    -Argument ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $runner + '"')
# Every 15 minutes from 09:00 to 23:59 local time, Monday to Friday; the runner decides the ET slot.
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At '09:00'
$repeat = New-ScheduledTaskTrigger -Once -At '09:00' -RepetitionInterval (New-TimeSpan -Minutes 15) -RepetitionDuration (New-TimeSpan -Hours 15)
$trigger.Repetition = $repeat.Repetition
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 1) -StartWhenAvailable
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings `
    -Description 'AVSHUNTER S8 data-only macro refresh: measured inputs, operating cycle and board; no model call, no budget, never the pipeline macro packet.' | Out-Null
Disable-ScheduledTask -TaskName $taskName | Out-Null
Get-ScheduledTask -TaskName $taskName | Select-Object TaskName, State
