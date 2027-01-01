param(
    [ValidateSet('start', 'stop', 'restart', 'status')]
    [string]$Action = 'start'
)

$ErrorActionPreference = 'Stop'
$backend = Join-Path $PSScriptRoot 'backend'
$frontend = Join-Path $PSScriptRoot 'frontend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
$runtime = Join-Path $PSScriptRoot '.local'
$services = @('executor', 'api', 'worker', 'web')
$urls = @{
    executor = 'http://127.0.0.1:8765/health'
    api = 'http://127.0.0.1:8000/api/v1/ready'
    web = 'http://127.0.0.1:5173/api/v1/ready'
}

function Get-LocalServiceProcess($name) {
    $file = Join-Path $runtime "$name.json"
    if (Test-Path -LiteralPath $file) {
        $saved = Get-Content -LiteralPath $file -Raw | ConvertFrom-Json
        $process = Get-Process -Id $saved.id -ErrorAction SilentlyContinue
        if ($process -and $process.StartTime.ToFileTimeUtc().ToString() -eq $saved.started) {
            return $process
        }
    }
}

function Invoke-LocalDatabaseCheck([string]$mode) {
    Push-Location $backend
    try {
        @'
import sys
from sqlalchemy import text
from app.database import engine
with engine.connect() as db:
    if sys.argv[1] == "idle":
        for table in ("grading_tasks", "export_jobs", "projects"):
            if db.scalar(text(f"SELECT COUNT(*) FROM {table} WHERE status = 'running'")):
                sys.exit("Active jobs detected. Wait for completion and try again.")
    elif sys.argv[1] == "worker":
        import time
        for i in range(30):
            if db.scalar(text("SELECT COUNT(*) FROM worker_status WHERE heartbeat >= :since"),
                         {"since": sys.argv[2]}):
                break
            time.sleep(1)
        else:
            sys.exit("No new worker heartbeat.")
    else:
        db.execute(text("SELECT 1"))
'@ | & $python - $mode $script:since
        if ($LASTEXITCODE -ne 0) { throw "Check failed ($mode). Check MySQL and .local logs." }
    } finally {
        Pop-Location
    }
}

function Start-LocalService($name, $exe, $arguments, $directory) {
    $process = Start-Process -FilePath $exe -ArgumentList $arguments -WorkingDirectory $directory `
        -WindowStyle Hidden -PassThru -RedirectStandardOutput "$runtime\$name.out.log" `
        -RedirectStandardError "$runtime\$name.err.log"
    @{ id = $process.Id; started = $process.StartTime.ToFileTimeUtc().ToString() } |
        ConvertTo-Json | Set-Content -LiteralPath "$runtime\$name.json"
    for ($i = 0; $i -lt 40; $i++) {
        if ($process.HasExited) { break }
        if ($name -eq 'worker') {
            Invoke-LocalDatabaseCheck worker
            if (-not $process.HasExited) { return }
            break
        }
        try {
            $response = Invoke-RestMethod -Uri $urls[$name] -TimeoutSec 2
            if ($response.ok -and -not $process.HasExited) { return }
        } catch { }
        Start-Sleep -Milliseconds 500
    }
    throw "Startup failed for $name. See $runtime\$name.err.log"
}

function Show-LocalServices {
    foreach ($name in $services) {
        $process = Get-LocalServiceProcess $name
        if (-not $process) { Write-Host "$name - not managed or stopped"; continue }
        Write-Host "$name - running (PID $($process.Id))"
    }
}

if ($Action -eq 'status') { Show-LocalServices; return }
if ($Action -ne 'stop') {
    foreach ($path in @($python, "$backend\.env", "$backend\executor\.env", "$frontend\node_modules\vite\bin\vite.js")) {
        if (-not (Test-Path -LiteralPath $path)) { throw "Missing $path" }
    }
    $node = (Get-Command node.exe).Source
    $shell = (Get-Process -Id $PID).Path
    New-Item -ItemType Directory -Force -Path $runtime | Out-Null
    Invoke-LocalDatabaseCheck ready
}
if ($Action -in 'stop', 'restart') {
    if (Get-LocalServiceProcess worker) { Invoke-LocalDatabaseCheck idle }
    foreach ($name in @('web', 'api', 'worker', 'executor')) {
        $process = Get-LocalServiceProcess $name
        if ($process) {
            & taskkill.exe /PID $process.Id /T /F | Out-Null
            if ($LASTEXITCODE -ne 0 -and -not $process.HasExited) { throw "Cannot stop $name" }
            Write-Host "$name - stopped"
        }
    }
    if ($Action -eq 'stop') { return }
    Start-Sleep -Seconds 1
}
$ports = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port
foreach ($port in @(5173, 8000, 8765)) {
    if ($ports -contains $port) { throw "Port $port is busy. Check status before starting another instance." }
}
if (Get-LocalServiceProcess worker) { throw 'Worker is already running. Use restart.' }
$script:since = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
Start-LocalService executor $shell '-NoProfile -NonInteractive -File .\run.ps1' "$backend\executor"
Start-LocalService api $python '-m uvicorn app.main:app --host 127.0.0.1 --port 8000' $backend
Start-LocalService worker $python '-m app.worker' $backend
Start-LocalService web $node 'node_modules/vite/bin/vite.js --strictPort' $frontend
Show-LocalServices
Write-Host 'Open http://127.0.0.1:5173/'
