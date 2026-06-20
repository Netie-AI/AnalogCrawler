# Register Windows Scheduled Task for 24/7 Analog KG crawler (runs at logon + restarts if stopped).
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$StartScript = Join-Path $Root "scripts\start_daemon.ps1"
$TaskName = "AnalogKG-Crawler"

$Action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$StartScript`"" `
    -WorkingDirectory $Root

$TriggerLogon = New-ScheduledTaskTrigger -AtLogOn
$TriggerRepeat = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 15) -RepetitionDuration (New-TimeSpan -Days 3650)

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger @($TriggerLogon, $TriggerRepeat) -Settings $Settings -Force | Out-Null

Write-Host "Scheduled task '$TaskName' registered."
Write-Host "  - Starts at logon"
Write-Host "  - Re-runs every 15 minutes (skips if already running)"
Write-Host "  - Auto-restarts on failure"
Write-Host ""
Write-Host "Start now:"
Write-Host "  powershell -ExecutionPolicy Bypass -File `"$StartScript`""
