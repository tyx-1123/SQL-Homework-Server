"""Validate and preview teacher reference SQL in a disposable MySQL database."""

from ..config import get_settings
from .langgraph_flow import FlowError, SqlExecutionError, _executor


def check_reference_sql(sql: str) -> None:
    if not sql.strip():
        raise ValueError("请填写标准 SQL")
    if len(sql) > 80_000 or len(sql.encode("utf-8")) > 500_000:
        raise ValueError("标准 SQL 不能超过 80,000 字符 / 500 KB")


def preview_reference_sql(sql: str) -> dict:
    check_reference_sql(sql)
    settings = get_settings()
    if not settings.executor_token:
        raise RuntimeError("SQL 执行器尚未配置")
    try:
        data = _executor("/reference/preview", {"sql": sql})
    except SqlExecutionError as exc:
        raise ValueError(f"标准 SQL 执行失败：{exc}") from exc
    except FlowError as exc:
        raise RuntimeError(f"标准 SQL 预览失败：{exc}") from exc
    result = data.get("result_preview")
    if data.get("status") != "evaluated" or not isinstance(result, dict):
        raise RuntimeError("执行器未返回标准 SQL 结果")
    if not result.get("columns"):
        raise ValueError("标准 SQL 最后一条语句必须返回结果表")
    if result.get("truncated"):
        raise ValueError("标准 SQL 结果超过 100 行，当前无法自动比对")
    return result
