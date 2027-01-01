"""Client for the restricted SQL executor. The business backend never runs student SQL itself."""

import requests

from ..config import get_settings


class SandboxError(Exception):
    pass


def _post(path: str, payload: dict) -> dict:
    settings = get_settings()
    if not settings.executor_base_url or not settings.executor_token or settings.executor_token.startswith("replace-with"):
        raise SandboxError("未配置 SQL 执行器，请联系管理员")
    try:
        response = requests.post(
            settings.executor_base_url.rstrip("/") + path,
            json=payload,
            headers={"Authorization": f"Bearer {settings.executor_token}"},
            timeout=max(40, payload.get("timeout_ms", 0) / 1000 + 10),
        )
    except requests.RequestException as exc:
        raise SandboxError(f"SQL 执行器不可达：{exc}") from exc

    try:
        data = response.json()
    except ValueError as exc:
        raise SandboxError("SQL 执行器返回了无法解析的内容") from exc

    if path == "/sandbox/execute" and response.status_code == 422:
        return data
    if response.status_code >= 400:
        raise SandboxError(data.get("message") or data.get("error") or "SQL 执行失败")
    return data


def create_session(student_context: str) -> dict:
    data = _post("/sandbox/session", {"student_context": student_context})
    if data.get("status") != "ready":
        raise SandboxError(data.get("message") or "沙箱初始化失败")
    return data


def ensure_student(student_context: str) -> str:
    data = _post("/student/ensure", {"student_context": student_context})
    if data.get("status") != "ready" or not data.get("database"):
        raise SandboxError(data.get("message") or "学生数据库初始化失败")
    return str(data["database"])


def execute(student_context: str, sql: str, timeout_ms=5000, row_limit=100) -> dict:
    return _post("/sandbox/execute", {"student_context": student_context, "sql": sql,
                                      "timeout_ms": timeout_ms, "row_limit": row_limit})


def explain(student_context: str, sql: str) -> dict:
    return _post("/sandbox/explain", {"student_context": student_context, "sql": sql})
