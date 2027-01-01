$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here
if (-not (Test-Path (Join-Path $here ".env"))) {
    throw "缺少 backend/executor/.env，请复制 backend/executor/.env.example 并填写 MySQL 和执行器配置"
}
Get-Content (Join-Path $here ".env") | ForEach-Object {
    if ($_ -match "^\s*([^#][^=]*)=(.*)$") {
        [Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim(), "Process")
    }
}
$python = Join-Path $here "..\.venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) { throw "缺少 Python 虚拟环境，请先安装 backend/requirements.txt" }
& $python (Join-Path $here "real_backend.py") --host 127.0.0.1 --port 8765
