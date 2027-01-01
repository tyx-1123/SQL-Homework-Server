$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here
if (-not (Test-Path (Join-Path $here ".env"))) { throw "缺少 backend/.env" }
$python = Join-Path $here ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) { throw "缺少 Python 虚拟环境" }
& $python -m app.worker
