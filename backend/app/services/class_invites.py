"""One active classroom invitation, shared by all students in that class."""
import re
import secrets
from datetime import datetime
from sqlalchemy import or_

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import ClassInvite
from . import login_guard

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(8))


def issue_invite(db: Session, class_id: str, previous: str | None, expiry=None) -> str:
    # The caller has locked the classroom. Stale teacher tabs cannot rotate a newer code.
    current = db.query(ClassInvite).filter_by(class_id=class_id).with_for_update().one_or_none()
    if current and not previous:
        return current.code
    if previous and (not current or current.code != previous):
        raise HTTPException(409, "邀请码已变化，请刷新班级列表后重试")
    if current:
        current.class_id = None
        db.flush()
    for _ in range(5):
        code = generate_code()
        try:
            with db.begin_nested():
                db.add(ClassInvite(code=code, class_id=class_id, expires_at=expiry))
                db.flush()
            return code
        except IntegrityError as exc:
            if exc.orig.args[0] != 1062:
                raise
    raise HTTPException(503, "邀请码生成失败，请稍后重试")


def active_invite():
    return or_(ClassInvite.expires_at.is_(None), ClassInvite.expires_at > datetime.now())


def resolve_invite(db: Session, value: str, source: str) -> str:
    key = f"invite:{source}"
    if login_guard.blocked(key):
        raise HTTPException(429, "邀请码尝试过多，请稍后再试")
    value = value.strip()
    if not re.fullmatch(r"[a-zA-Z0-9]{8}", value):
        raise HTTPException(422, "请输入 8 位字母或数字组成的班级邀请码")
    # Hold a shared lock through registration or enrollment, including a concurrent reset.
    class_id = (db.query(ClassInvite.class_id).filter_by(code=value.upper())
                .filter(active_invite())
                .with_for_update(read=True).scalar())
    if not class_id:
        login_guard.failed(key)
        raise HTTPException(422, "邀请码无效或已失效，请向教师确认最新邀请码")
    login_guard.succeeded(key)
    return class_id
