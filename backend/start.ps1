$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here

# Each child runs its own script so executor/.env vars don't leak into the API process.
function Start-Child($script, $logPrefix) {
    Start-Process powershell -PassThru -NoNewWindow `
        -ArgumentList "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $script `
        -RedirectStandardOutput "$logPrefix.stdout.log" `
        -RedirectStandardError "$logPrefix.stderr.log"
}

$children = @()
try {
    if (Test-Path (Join-Path $here "executor\.env")) {
        $children += Start-Child (Join-Path $here "executor\run.ps1") (Join-Path $here "executor\executor")
        Write-Host "执行器已启动 (127.0.0.1:8765)，日志 executor\executor.*.log"
    } else {
        Write-Warning "缺少 executor\.env，跳过 SQL 执行器"
    }
    $children += Start-Child (Join-Path $here "worker.ps1") (Join-Path $here "worker")
    Write-Host "Worker 已启动，日志 worker.*.log"

    & (Join-Path $here "run.ps1")
} finally {
    foreach ($p in $children) {
        if (-not $p.HasExited) { taskkill /T /F /PID $p.Id | Out-Null }
    }
    Write-Host "已停止执行器和 worker"
}
