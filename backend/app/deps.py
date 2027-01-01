import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .database import get_db
from .models import Assignment, ClassRoom, User
from .security import decode_token

bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录")
    try:
        payload = decode_token(credentials.credentials)
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录已过期")
    user = db.get(User, payload.get("sub"))
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户不存在")
    if user.role == "teacher" and not user.teacher_approved:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="教师账号待平台管理员审核")
    return user


def require_course_user(user: User = Depends(get_current_user)) -> User:
    if user.platform_admin or user.role not in ("student", "teacher"):
        raise HTTPException(403, "仅教师和学生可使用教学功能")
    return user


def require_teacher(user: User = Depends(require_course_user)) -> User:
    if user.role != "teacher":
        raise HTTPException(403, "需要教师权限")
    return user


def require_platform(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin" or not user.platform_admin:
        raise HTTPException(403, "需要平台管理员权限")
    return user


def class_scope(db, teacher, column):
    return column.in_(db.query(ClassRoom.id).filter_by(teacher_id=teacher.id))


def require_room(db, teacher, class_id):
    if not db.query(ClassRoom.id).filter_by(id=class_id, teacher_id=teacher.id).first():
        raise HTTPException(403, "无权管理该班级")


def require_assignment(db, teacher, assignment_id):
    require_room(db, teacher, db.query(Assignment.class_id).filter_by(id=assignment_id).scalar())
