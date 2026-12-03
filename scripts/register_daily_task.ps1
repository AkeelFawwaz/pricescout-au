<#
.SYNOPSIS
    Schedules the PriceScout daily price check with Windows Task Scheduler.

.DESCRIPTION
    Creates (or updates) a task for the current user that runs scripts\daily_check.cmd once a day.
    If the PC was off or asleep at that time, the task runs as soon as it's back on.
    No administrator rights are needed. Output goes to logs\track.log.

.EXAMPLE
    .\scripts\register_daily_task.ps1                 # every day at 7:00 am
    .\scripts\register_daily_task.ps1 -Time 18:30     # every day at 6:30 pm
    .\scripts\register_daily_task.ps1 -Remove         # delete the task
#>
param(
    [string]$Time = "07:00",
    [string]$TaskName = "PriceScout daily price check",
    [switch]$Remove
)

$ErrorActionPreference = "Stop"

if ($Remove) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed scheduled task '$TaskName'."
    return
}

$root = Split-Path -Parent $PSScriptRoot
$runner = Join-Path $PSScriptRoot "daily_check.cmd"
if (-not (Test-Path (Join-Path $root ".venv\Scripts\python.exe"))) {
    throw "No virtual environment found at $root\.venv. Create it first (see README)."
}

$action = New-ScheduledTaskAction -Execute $runner -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2) -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Description "Checks tracked PriceScout searches with live prices and records them." -Force | Out-Null

Write-Host "Scheduled '$TaskName' daily at $Time."
Write-Host "Run it now with:   Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "See results in:    $root\logs\track.log"
