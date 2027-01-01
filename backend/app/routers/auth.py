from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user
from ..models import AuditEvent, User
from ..schemas import LoginIn, LoginOut, RegisterIn, TeacherRegisterIn, TeacherRegisterOut, UserOut
from ..security import create_token, hash_password, verify_password
from ..services import login_guard, sandbox, student_context
from ..services.class_invites import resolve_invite
from ..serializers import user_out

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=LoginOut, status_code=201)
def register(payload: RegisterIn, request: Request, db: Session = Depends(get_db)):
    account = payload.account.strip()
    name = payload.name.strip()
    student_no = payload.student_no.strip()
    if not name or not student_no:
        raise HTTPException(status_code=422, detail="姓名和学号不能为空")
    host = request.client.host if request.client else "unknown"
    class_id = resolve_invite(db, payload.invite_code, f"register:{host}")
    if db.query(User.id).filter((func.lower(User.account) == account.lower()) | (User.student_no == student_no)).first():
        raise HTTPException(status_code=409, detail="登录账号或学号已存在")
    user = User(account=account, name=name, role="student", student_no=student_no,
                class_id=class_id, password_hash=hash_password(payload.password))
    db.add(user)
    try:
        db.flush()
        db.add(AuditEvent(actor=user.id, action="join_class", target=class_id))
        sandbox.ensure_student(student_context.build(user.id, user.student_no))
        db.commit()
    except (sandbox.SandboxError, ValueError) as exc:
        db.rollback()
        raise HTTPException(status_code=502, detail=f"学生数据库初始化失败：{exc}") from exc
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="登录账号或学号已存在")
    db.refresh(user)
    return {"token": create_token(user.id, user.role), "user": user_out(user, db)}


@router.post("/register/teacher", response_model=TeacherRegisterOut, status_code=201)
def register_teacher(payload: TeacherRegisterIn, db: Session = Depends(get_db)):
    account = payload.account.strip()
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="姓名不能为空")
    if db.query(User.id).filter(func.lower(User.account) == account.lower()).first():
        raise HTTPException(status_code=409, detail="登录账号已存在")
    user = User(account=account, name=name, role="teacher", teacher_approved=False,
                password_hash=hash_password(payload.password))
    db.add(user)
    try:
        db.flush()
        db.add(AuditEvent(actor=user.id, action="register_teacher", target=user.id))
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="登录账号已存在") from exc
    return {"message": "教师账号已提交注册，请等待平台管理员审核后登录。", "pending_approval": True}


@router.post("/login", response_model=LoginOut)
def login(payload: LoginIn, request: Request, db: Session = Depends(get_db)):
    key = f"{request.client.host if request.client else 'unknown'}:{payload.account.lower()}"
    if login_guard.blocked(key):
        raise HTTPException(status_code=429, detail="登录尝试过多，请稍后再试")
    user = db.query(User).filter(User.account == payload.account).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        login_guard.failed(key)
        raise HTTPException(status_code=401, detail="账号或密码错误")
    if user.role == "teacher" and not user.teacher_approved:
        raise HTTPException(status_code=403, detail="教师账号待平台管理员审核")
    login_guard.succeeded(key)
    return {"token": create_token(user.id, user.role), "user": user_out(user, db)}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return user_out(user, db)
