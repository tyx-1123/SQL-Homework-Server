import csv
import io

from pydantic import ValidationError
from fastapi import UploadFile, APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import require_platform
from ..models import Assignment, AuditEvent, ClassRoom, ExportJob, Project, SandboxSession, Submission, User
from ..schemas import ManagedUserCreate, ManagedUserOut, ManagedUserUpdate
from ..security import hash_password
from ..services import sandbox, student_context
from ..serializers import class_name, fmt

router = APIRouter(prefix="/users", tags=["users"])


def _out(user: User, room_name: str) -> dict:
    return {
        "id": user.id, "account": user.account, "name": user.name,
        "role": user.role, "teacher_approved": user.teacher_approved,
        "student_no": user.student_no,
        "class_id": user.class_id, "class_name": room_name,
        "created_at": fmt(user.created_at),
    }


def _validate(payload: ManagedUserCreate | ManagedUserUpdate, db: Session, user_id: str | None = None) -> tuple[str, str, str | None, str | None]:
    account = payload.account.strip()
    name = payload.name.strip()
    student_no = (payload.student_no or "").strip() or None
    if not name:
        raise HTTPException(422, "姓名不能为空")
    existing = db.query(User).filter(func.lower(User.account) == account.lower()).first()
    if existing and existing.id != user_id:
        raise HTTPException(409, "登录账号或学号已存在")
    if payload.role == "student":
        if payload.class_id is not None and db.get(ClassRoom, payload.class_id) is None:
            raise HTTPException(422, "请选择有效班级")
        if not student_no:
            raise HTTPException(422, "学生必须填写学号")
        return account, name, student_no, payload.class_id
    return account, name, None, None


def _has_history(user_id: str, db: Session) -> bool:
    return db.query(or_(
        db.query(Submission).filter_by(student_id=user_id).exists(),
        db.query(Project).filter_by(student_id=user_id).exists(),
        db.query(SandboxSession).filter_by(student_id=user_id).exists(),
        db.query(Assignment).filter_by(created_by=user_id).exists(),
        db.query(ExportJob).filter_by(requested_by=user_id).exists(),
    )).scalar()


@router.get("", response_model=list[ManagedUserOut])
def list_users(keyword: str = "", role: str = "", class_id: str = "", admin: User = Depends(require_platform), db: Session = Depends(get_db)):
    query = db.query(User, ClassRoom.name).outerjoin(ClassRoom, ClassRoom.id == User.class_id)
    if role in ("student", "teacher", "admin"):
        query = query.filter(User.role == role)
    if class_id:
        query = query.filter(User.class_id == class_id)
    if keyword.strip():
        like = f"%{keyword.strip()}%"
        query = query.filter(or_(User.account.like(like), User.name.like(like), User.student_no.like(like)))
    return [
        _out(user, room or "")
        for user, room in query.order_by(User.created_at.desc(), User.id.desc())
    ]


@router.post("", response_model=ManagedUserOut, status_code=201)
def create_user(payload: ManagedUserCreate, admin: User = Depends(require_platform), db: Session = Depends(get_db)):
    account, name, student_no, class_id = _validate(payload, db)
    user = User(account=account, name=name, role=payload.role, student_no=student_no,
                class_id=class_id, teacher_approved=True,
                platform_admin=False, password_hash=hash_password(payload.password))
    db.add(user)
    try:
        db.flush()
        db.add(AuditEvent(actor=admin.id, action="create_user", target=user.id, details={"role": user.role}))
        if user.role == "student":
            sandbox.ensure_student(student_context.build(user.id, user.student_no))
        db.commit()
    except (sandbox.SandboxError, ValueError) as exc:
        db.rollback()
        raise HTTPException(502, f"学生数据库初始化失败：{exc}") from exc
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "登录账号或学号已存在")
    db.refresh(user)
    return _out(user, class_name(db, user.class_id))


@router.post("/import")
def import_students(file: UploadFile, admin: User = Depends(require_platform), db: Session = Depends(get_db)):
    content = file.file.read(512001)
    if len(content) > 512000:
        raise HTTPException(413, "文件超过 500 KB")
    rooms = dict(db.query(ClassRoom.name, ClassRoom.id).all())
    students = []
    seen = set()
    try:
        reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
        for line, row in enumerate(reader, 2):
            if line > 201:
                raise HTTPException(422, "一次最多导入 200 人")
            item = ManagedUserCreate(account=row["账号"].strip(), name=row["姓名"].strip(),
                                     student_no=row["学号"].strip(), password=row["初始密码"],
                                     class_id=rooms[row["班级"].strip()])
            account, name, number, room = _validate(item, db)
            if account.lower() in seen:
                raise HTTPException(422, f"第 {line} 行账号重复")
            seen.add(account.lower())
            students.append(User(account=account, name=name, role="student", student_no=number,
                                 class_id=room, password_hash=hash_password(item.password)))
    except (KeyError, UnicodeError, ValidationError, csv.Error, AttributeError) as exc:
        raise HTTPException(422, "请检查 UTF-8 CSV 的表头、已有班级、账号及密码格式") from exc
    if not students:
        raise HTTPException(422, "没有可导入的学生")
    # Student databases are provisioned lazily by sandbox_session.
    db.add_all(students)
    db.add(AuditEvent(actor=admin.id, action="import_students", target=admin.id, details={"count": len(students)}))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "账号或学号重复，未导入") from exc
    return {"count": len(students)}


@router.get("/{user_id}", response_model=ManagedUserOut)
def get_user(user_id: str, admin: User = Depends(require_platform), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "用户不存在")
    return _out(user, class_name(db, user.class_id))


@router.post("/{user_id}/approve-teacher", response_model=ManagedUserOut)
def approve_teacher(user_id: str, admin: User = Depends(require_platform), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None or user.role != "teacher":
        raise HTTPException(404, "教师账号不存在")
    if not user.teacher_approved:
        user.teacher_approved = True
        db.add(AuditEvent(actor=admin.id, action="approve_teacher", target=user.id))
        db.commit()
        db.refresh(user)
    return _out(user, class_name(db, user.class_id))


@router.patch("/{user_id}", response_model=ManagedUserOut)
def update_user(user_id: str, payload: ManagedUserUpdate, admin: User = Depends(require_platform), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "用户不存在")
    if user.platform_admin and payload.role != "admin":
        raise HTTPException(409, "不能将平台管理员改为其他角色")
    if payload.role == "admin" and not user.platform_admin:
        raise HTTPException(409, "不能通过用户编辑创建平台管理员")
    if user.role != payload.role and db.query(ClassRoom.id).filter_by(teacher_id=user.id).first():
        raise HTTPException(409, "请先转交该教师负责的班级")
    if user.role != payload.role and _has_history(user.id, db):
        raise HTTPException(409, "该账户已有作业或提交记录，不能更改角色")
    account, name, student_no, class_id = _validate(payload, db, user_id)
    if user.role == "student" and student_no != user.student_no and _has_history(user.id, db):
        raise HTTPException(409, "该学生已有作业或沙箱记录，不能更改学号，以免更换个人数据库")
    db.add(AuditEvent(actor=admin.id, action="update_user", target=user.id,
                      details={"role": payload.role, "password_changed": bool(payload.password)}))
    if payload.password and not 8 <= len(payload.password) <= 128:
        raise HTTPException(422, "密码长度须为 8 至 128 位")
    user.account, user.name, user.role = account, name, payload.role
    user.student_no, user.class_id = student_no, class_id
    if payload.password:
        user.password_hash = hash_password(payload.password)
    try:
        if user.role == "student":
            sandbox.ensure_student(student_context.build(user.id, user.student_no))
        db.commit()
    except (sandbox.SandboxError, ValueError) as exc:
        db.rollback()
        raise HTTPException(502, f"学生数据库初始化失败：{exc}") from exc
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "登录账号或学号已存在")
    return _out(user, class_name(db, user.class_id))


@router.delete("/{user_id}", status_code=204)
def delete_user(user_id: str, admin: User = Depends(require_platform), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "用户不存在")
    if user.id == admin.id:
        raise HTTPException(409, "不能删除当前登录的账户")
    if user.platform_admin:
        raise HTTPException(409, "不能删除平台管理员")
    if db.query(ClassRoom.id).filter_by(teacher_id=user.id).first() or _has_history(user.id, db):
        raise HTTPException(409, "该账户已有作业、提交、沙箱或导出记录，不能删除")
    db.add(AuditEvent(actor=admin.id, action="delete_user", target=user.id))
    db.delete(user)
    db.commit()
    return Response(status_code=204)
