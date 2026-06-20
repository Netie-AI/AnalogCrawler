# Start Crawler Surveillance Dashboard on http://localhost:2026
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root

$Port = 2026
$PidFile = Join-Path $Root "surveillance\state\surveillance.pid"

New-Item -ItemType Directory -Force -Path (Split-Path $PidFile) | Out-Null

if (Test-Path $PidFile) {
    $OldPid = Get-Content $PidFile -ErrorAction SilentlyContinue
    if ($OldPid -and (Get-Process -Id $OldPid -ErrorAction SilentlyContinue)) {
        Write-Host "Surveillance already running (PID $OldPid) -> http://localhost:$Port"
        exit 0
    }
}

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $Python = "python"
}

Write-Host "Starting Crawler Surveillance -> http://localhost:$Port"
$proc = Start-Process -FilePath $Python `
    -ArgumentList @("surveillance/server.py") `
    -WorkingDirectory $Root `
    -WindowStyle Hidden `
    -PassThru

$proc.Id | Out-File -FilePath $PidFile -Encoding ascii
Write-Host "Surveillance started (PID $($proc.Id))"
Write-Host "  Left:  Digital Crawler  E:\Digital_KG"
Write-Host "  Right: Analog Crawler   E:\Analog KG"
