$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here
if (-not (Test-Path (Join-Path $here ".env"))) {
    throw "缺少 backend/.env，请先复制 backend/.env.example 为 .env 并填写"
}
$python = Join-Path $here ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) { throw "缺少 Python 虚拟环境，请在 backend 目录运行 python -m venv .venv 和 .venv\Scripts\python.exe -m pip install -r requirements.txt" }
& $python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
