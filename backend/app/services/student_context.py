"""Signed context that proves which student owns an executor schema."""

import hashlib
import hmac
import time

from ..config import get_settings


def build(student_id: str, student_no: str | None = None, ttl_seconds: int = 10 * 60) -> str:
    settings = get_settings()
    if not settings.student_context_secret or settings.student_context_secret.startswith("replace-with"):
        raise ValueError("尚未配置学生上下文密钥")
    expiry = int(time.time()) + ttl_seconds
    if not student_no:
        raise ValueError("学生学号未设置")
    student_hex = student_no.encode("utf-8").hex()
    payload = f"{student_id}.{student_hex}.{expiry}"
    signature = hmac.new(
        settings.student_context_secret.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload}.{signature}"
