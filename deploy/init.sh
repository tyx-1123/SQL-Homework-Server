#!/bin/sh
# Generate only the root Compose configuration. Never overwrite an existing installation.
set -eu
cd "$(dirname "$0")/.."
umask 077
set -C
command -v openssl >/dev/null || { echo "需要 openssl" >&2; exit 1; }
if [ -e .env ] || [ -L .env ]; then
  echo "已有 .env，已保留原配置。" >&2
  exit 1
fi
{
  cat <<'EOF'
# 填入域名（不带协议和路径）、模型密钥，核对模型名称。
APP_DOMAIN=
LLM_API_KEY=
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-4o-mini
LLM_VISION_MODEL=gpt-4o
ADMIN_ACCOUNT=teacher
# 首次启动后请保留以下随机值。数据库口令使用十六进制。
EOF
  for key in ADMIN_PASSWORD APP_ROOT_PASSWORD APP_DB_PASSWORD SANDBOX_ROOT_PASSWORD SANDBOX_DB_PASSWORD JWT_SECRET EXECUTOR_TOKEN STUDENT_CONTEXT_SECRET; do
    value=$(openssl rand -hex 24)
    printf '%s=%s\n' "$key" "$value"
  done
} > .env
echo "已创建 .env。请填写 APP_DOMAIN 和 LLM_API_KEY，再运行 docker compose config --quiet。"
