# Create (or update) the Windows scheduled task that runs scripts\run_monthly.bat
# on day 1 of every month.
#
#   powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Time 07:45
#
# The task runs as the current user while they are logged on (a locked screen is fine).
# It wakes the PC from sleep, starts as soon as possible if the PC was off at that time,
# and also runs on battery.
param(
    [string]$Time = "08:17",
    [string]$TaskName = "Weplan monthly export"
)
$ErrorActionPreference = "Stop"
$bat = Join-Path $PSScriptRoot "run_monthly.bat"
if (-not (Test-Path $bat)) { throw "Not found: $bat" }

schtasks /Create /F /TN $TaskName /TR "`"$bat`"" /SC MONTHLY /D 1 /ST $Time | Out-Host
if ($LASTEXITCODE -ne 0) { throw "schtasks failed with exit code $LASTEXITCODE" }

$task = Get-ScheduledTask -TaskName $TaskName
$task.Settings.WakeToRun = $true
$task.Settings.StartWhenAvailable = $true
$task.Settings.DisallowStartIfOnBatteries = $false
$task.Settings.StopIfGoingOnBatteries = $false
$task.Settings.ExecutionTimeLimit = "P3D"
Set-ScheduledTask -InputObject $task | Out-Null

Write-Host ""
Write-Host "Task '$TaskName' runs $bat on day 1 of every month at $Time."
Write-Host "Run it now:   schtasks /Run /TN `"$TaskName`""
Write-Host "Remove it:    schtasks /Delete /TN `"$TaskName`" /F"
Write-Host "Output goes to the logs folder next to scripts."
