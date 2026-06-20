# Start the Analog Circuit Intelligence Database 24/7 crawler daemon.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root

$DataRoot = "E:\Analog KG"
$LogDir = Join-Path $DataRoot "logs"
$PidFile = Join-Path $DataRoot "state\daemon.pid"

foreach ($dir in @($DataRoot, "$DataRoot\exports", "$DataRoot\downloads", "$DataRoot\cache", "$DataRoot\logs", "$DataRoot\state")) {
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
}

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Error "Virtual env not found. Run: python -m venv .venv; pip install -r requirements.txt"
}

# Stop existing daemon if running (or clear stale PID)
if (Test-Path $PidFile) {
    $OldPid = Get-Content $PidFile -ErrorAction SilentlyContinue
    if ($OldPid -and (Get-Process -Id $OldPid -ErrorAction SilentlyContinue)) {
        Write-Host "Stopping existing daemon (PID $OldPid)..."
        Stop-Process -Id $OldPid -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 2
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
}

$Env:PYTHONUNBUFFERED = "1"
$Env:ACID_DATA_DIR = $DataRoot
$Env:ACID_DOWNLOAD_DIR = Join-Path $DataRoot "downloads"
$Env:ACID_EXPORT_DIR = Join-Path $DataRoot "exports"
$Env:ACID_USE_DAG = "true"
$Env:ENABLE_POSTGRES = "false"
$Env:ENABLE_NEO4J = "false"
$Env:ENABLE_QDRANT = "false"
$Env:LOG_LEVEL = "INFO"

# Load env.local for Groq/OpenRouter keys and provider fallback chains
$EnvLocal = Join-Path $Root "env.local"
if (Test-Path $EnvLocal) {
    Get-Content $EnvLocal | ForEach-Object {
        if ($_ -match '^\s*#' -or $_ -match '^\s*$') { return }
        if ($_ -match '^([^=]+)=(.*)$') {
            $name = $matches[1].Trim()
            $value = $matches[2].Trim()
            if ($name -match '^ACID_|^GROQ_|^OPENROUTER_|^GITHUB_|^USPTO_|^ENABLE_|^LOG_LEVEL') {
                Set-Item -Path "Env:$name" -Value $value
            }
        }
    }
}

$OutLog = Join-Path $LogDir "daemon_stdout.log"
$ErrLog = Join-Path $LogDir "daemon_stderr.log"

Write-Host "Starting ACID daemon -> $DataRoot"
$proc = Start-Process -FilePath $Python `
    -ArgumentList @("-u", "project/composer/run_daemon.py", "--data-root", "`"$DataRoot`"") `
    -WorkingDirectory $Root `
    -WindowStyle Hidden `
    -RedirectStandardOutput $OutLog `
    -RedirectStandardError $ErrLog `
    -PassThru

$proc.Id | Out-File -FilePath $PidFile -Encoding ascii
Write-Host "Daemon started (PID $($proc.Id))"
Write-Host "Logs: $LogDir\daemon.log"
Write-Host "Products: $DataRoot\exports\products.json"
Write-Host "KG training: $DataRoot\exports\kg_training.jsonl"
