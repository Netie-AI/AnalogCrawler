# Stop the Analog KG crawler daemon.
$DataRoot = "E:\Analog KG"
$PidFile = Join-Path $DataRoot "state\daemon.pid"
if (-not (Test-Path $PidFile)) {
    Write-Host "No daemon PID file found."
    exit 0
}
$DaemonPid = Get-Content $PidFile -ErrorAction SilentlyContinue
if ($DaemonPid -and (Get-Process -Id $DaemonPid -ErrorAction SilentlyContinue)) {
    Stop-Process -Id $DaemonPid -Force
    Write-Host "Stopped daemon (PID $DaemonPid)."
} else {
    Write-Host "Daemon not running."
}
Remove-Item $PidFile -ErrorAction SilentlyContinue
