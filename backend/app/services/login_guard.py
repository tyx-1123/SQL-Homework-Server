"""Small per-process guard for failed logins.

A reverse proxy should also rate-limit /auth/login across workers and hosts.
"""

import threading
import time

from ..config import get_settings

_lock = threading.Lock()
_attempts: dict[str, list[float]] = {}


def blocked(key: str, *, window_seconds: int | None = None) -> bool:
    now = time.monotonic()
    settings = get_settings()
    window = settings.login_window_seconds if window_seconds is None else window_seconds
    with _lock:
        recent = [stamp for stamp in _attempts.get(key, []) if now - stamp < window]
        if recent:
            _attempts[key] = recent
        else:
            _attempts.pop(key, None)
        return len(recent) >= settings.login_max_attempts


def failed(key: str) -> None:
    with _lock:
        _attempts.setdefault(key, []).append(time.monotonic())


def succeeded(key: str) -> None:
    with _lock:
        _attempts.pop(key, None)
