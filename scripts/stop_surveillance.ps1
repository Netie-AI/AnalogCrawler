# Stop surveillance dashboard
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$PidFile = Join-Path $Root "surveillance\state\surveillance.pid"
if (Test-Path $PidFile) {
    $DaemonPid = Get-Content $PidFile -ErrorAction SilentlyContinue
    if ($DaemonPid -and (Get-Process -Id $DaemonPid -ErrorAction SilentlyContinue)) {
        Stop-Process -Id $DaemonPid -Force
        Write-Host "Stopped surveillance (PID $DaemonPid)"
    }
    Remove-Item $PidFile -ErrorAction SilentlyContinue
}
