from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "SQL 作业判研平台"
    demo_mode: bool = False
    environment: str = "development"
    database_url: str

    jwt_secret: str = "change-me"
    jwt_expire_minutes: int = 720
    grading_concurrency: int = 3
    project_concurrency: int = Field(1, ge=1, le=4)
    model_daily_calls: int = Field(1000, ge=1)
    model_daily_budget: float = Field(0, ge=0)
    grading_max_attempts: int = Field(3, ge=1, le=5)
    input_price_per_million: float = Field(0, ge=0)
    output_price_per_million: float = Field(0, ge=0)
    login_max_attempts: int = 5
    login_window_seconds: int = 900

    admin_account: str = ""
    admin_password: str = ""
    admin_name: str = "平台管理员"

    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_vision_model: str = "gpt-4o"

    executor_base_url: str = "http://127.0.0.1:8765"
    executor_token: str = ""

    student_context_secret: str = ""

    sandbox_row_limit: int = 100
    sandbox_timeout_seconds: int = 5

    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    uploads_dir: str = "uploads"
    export_dir: str = "exports"

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    def validate_release(self) -> None:
        if self.model_daily_budget and min(self.input_price_per_million, self.output_price_per_million) <= 0:
            raise RuntimeError("启用每日费用预算时请设置输入和输出单价")
        if self.environment != "production":
            return
        if self.demo_mode:
            raise RuntimeError("生产环境不能开启 DEMO_MODE")
        if not self.database_url.startswith("mysql+pymysql://"):
            raise RuntimeError("生产环境必须使用 MySQL")
        if len(self.jwt_secret) < 32 or self.jwt_secret.startswith("replace-with"):
            raise RuntimeError("生产环境 JWT_SECRET 至少需要 32 字符")
        if not self.llm_base_url.startswith("https://"):
            raise RuntimeError("生产环境 LLM_BASE_URL 必须使用 HTTPS")
        if not self.llm_api_key or self.llm_api_key.startswith("replace-with"):
            raise RuntimeError("生产环境必须配置 LLM_API_KEY")
        if not self.admin_account or not self.admin_password or self.admin_password.startswith("replace-with"):
            raise RuntimeError("生产环境必须配置教师账号与安全密码")
        if not self.executor_token or self.executor_token.startswith("replace-with"):
            raise RuntimeError("生产环境必须配置执行器令牌")
        if not self.student_context_secret or self.student_context_secret.startswith("replace-with"):
            raise RuntimeError("生产环境必须配置学生上下文密钥")
        if not self.cors_origin_list or any(not origin.startswith("https://") for origin in self.cors_origin_list):
            raise RuntimeError("生产环境 CORS_ORIGINS 只能包含 HTTPS 前端域名")


@lru_cache
def get_settings() -> Settings:
    return Settings()
