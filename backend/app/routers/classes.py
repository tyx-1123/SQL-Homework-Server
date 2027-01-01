from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException, Response, Query
from sqlalchemy import case, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user, require_teacher, require_platform, require_room
from ..models import Assignment, AuditEvent, ClassInvite, ClassRoom, ExportJob, Submission, User
from ..serializers import user_out
from ..services.class_invites import active_invite, issue_invite, resolve_invite
from ..services.submission_queries import latest_submissions
from ..schemas import ClassCreate, ClassOption, ClassOut, ManagedClass, ClassSelectionIn, InviteOut, JoinClassIn, StudentOut, UserOut

router = APIRouter(prefix="/classes", tags=["classes"])


@router.get("/management", response_model=list[ManagedClass])
def managed_classes(admin: User = Depends(require_platform), db: Session = Depends(get_db)):
    return (db.query(ClassRoom.id, ClassRoom.name, ClassRoom.teacher_id, func.count(User.id).label("student_count"))
            .outerjoin(User, (User.class_id == ClassRoom.id) & (User.role == "student"))
            .group_by(ClassRoom.id, ClassRoom.name, ClassRoom.teacher_id)
            .order_by(ClassRoom.name).all())


@router.get("", response_model=list[ClassOut])
def list_classes(response: Response, admin: User = Depends(require_teacher), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    # 先按班级统计人数，避免学生和提交记录联表时重复计数。
    students = (
        db.query(User.class_id, func.count().label("total"))
        .filter(User.role == "student")
        .group_by(User.class_id)
        .subquery()
    )
    rows = (
        db.query(
            ClassRoom.id, ClassRoom.name, students.c.total, ClassInvite.code, ClassInvite.expires_at, ClassRoom.teacher_id,
            func.count(Assignment.id.distinct()), func.count(Submission.id),
            func.count(case((Submission.status == "passed", 1))),
        )
        .select_from(ClassRoom)
        .outerjoin(ClassInvite, ClassInvite.class_id == ClassRoom.id)
        .outerjoin(students, students.c.class_id == ClassRoom.id)
        .outerjoin(Assignment, Assignment.class_id == ClassRoom.id)
        .outerjoin(Submission, Submission.assignment_id == Assignment.id)
        .filter(ClassRoom.teacher_id == admin.id)
        .group_by(ClassRoom.id, ClassRoom.name, students.c.total, ClassInvite.code, ClassInvite.expires_at, ClassRoom.teacher_id)
        .order_by(ClassRoom.name)
    )
    return [
        {"id": room_id, "name": name, "student_count": student_count or 0, "invite_code": code,
         "teacher_id": owner, "expires_at": expiry.isoformat() if expiry else None,
         "assignment_count": assignments, "pass_rate": passed / total if total else 0.0}
        for room_id, name, student_count, code, expiry, owner, assignments, total, passed in rows
    ]


@router.post("", response_model=ClassOut, status_code=201)
def create_class(payload: ClassCreate, admin: User = Depends(require_teacher), db: Session = Depends(get_db)):
    name = payload.name.strip()
    if not name:
        raise HTTPException(422, "请填写班级名称")
    room = ClassRoom(name=name, teacher_id=admin.id)
    db.add(room)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "班级名称已存在") from exc
    db.add(AuditEvent(actor=admin.id, action="create_class", target=room.id))
    db.commit()
    return ClassOut(id=room.id, name=room.name, teacher_id=admin.id, student_count=0, assignment_count=0, pass_rate=0)


@router.put("/{class_id}/teacher/{teacher_id}")
def assign_teacher(class_id: str, teacher_id: str, admin: User = Depends(require_platform), db: Session = Depends(get_db)):
    room = db.get(ClassRoom, class_id, with_for_update=True)
    teacher_exists = db.query(User.id).filter(
        User.id == teacher_id,
        User.role == "teacher",
        User.platform_admin.is_(False),
        User.teacher_approved.is_(True),
    ).first()
    if not room or not teacher_exists:
        raise HTTPException(404, "班级或教师不存在")
    db.add(AuditEvent(actor=admin.id, action="assign_teacher", target=class_id,
                      details={"before": room.teacher_id, "after": teacher_id}))
    if room.teacher_id and room.teacher_id != teacher_id:
        # A term export can contain several classes. Rebuild under current permissions.
        former = db.get(User, room.teacher_id)
        if former and not former.platform_admin:
            db.query(ExportJob).filter_by(requested_by=former.id).update(
                {"owner": None, "status": "error", "file_path": None, "progress": 0})
    room.teacher_id = teacher_id
    db.commit()
    return {"ok": True}


@router.delete("/{class_id}/invite")
def close_invite(class_id: str, admin: User = Depends(require_teacher), db: Session = Depends(get_db)):
    require_room(db, admin, class_id)
    db.query(ClassInvite).filter_by(class_id=class_id).update({"class_id": None})
    db.add(AuditEvent(actor=admin.id, action="close_invite", target=class_id))
    db.commit()
    return {"ok": True}


@router.post("/{class_id}/invite", response_model=InviteOut)
def generate_invite(class_id: str, response: Response, previous: JoinClassIn | None = None,
                    days: int = Query(0, ge=0, le=365),
                    admin: User = Depends(require_teacher), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    if not db.query(ClassRoom.id).filter_by(id=class_id).with_for_update().first():
        raise HTTPException(404, "班级不存在")
    require_room(db, admin, class_id)
    expiry = datetime.now() + timedelta(days=days) if days else None
    code = issue_invite(db, class_id, previous.invite_code if previous else None, expiry)
    db.add(AuditEvent(actor=admin.id, action="reset_invite" if previous else "generate_invite", target=class_id))
    db.commit()
    return {"invite_code": code}


@router.get("/available", response_model=list[ClassOption])
def available_classes(response: Response, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Offer only open classrooms to students who have not joined a class yet."""
    response.headers["Cache-Control"] = "private, no-store"
    if user.role != "student":
        raise HTTPException(403, "仅学生可查询可选班级")
    if user.class_id:
        return []
    return (db.query(ClassRoom.id, ClassRoom.name)
            .join(ClassInvite, ClassInvite.class_id == ClassRoom.id)
            .filter(active_invite()).order_by(ClassRoom.name, ClassRoom.id).all())


@router.post("/join", response_model=UserOut)
def join_class(payload: ClassSelectionIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    student = (db.query(User).filter_by(id=user.id, role="student")
               .populate_existing().with_for_update().one_or_none())
    if not student:
        raise HTTPException(403, "仅学生可以加入班级")
    class_id = resolve_invite(db, payload.invite_code, f"student:{student.id}")
    if payload.class_id is not None and payload.class_id != class_id:
        raise HTTPException(422, "邀请码与所选班级不匹配，请核对班级和邀请码")
    if student.class_id and student.class_id != class_id:
        raise HTTPException(409, "你已加入其他班级，如需转班请联系教师")
    if not student.class_id:
        student.class_id = class_id
        db.add(AuditEvent(actor=student.id, action="join_class", target=class_id))
    db.commit()
    return user_out(student, db)


@router.get("/{class_id}/students", response_model=list[StudentOut])
def list_students(
    class_id: str,
    admin: User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    if db.get(ClassRoom, class_id) is None:
        raise HTTPException(status_code=404, detail="班级不存在")
    require_room(db, admin, class_id)
    latest = latest_submissions(db, include_grade=True)
    attempts = (
        db.query(Submission.student_id, latest.c.submission_count.label("count"), latest.c.final_score.label("score"))
        .join(latest, latest.c.id == Submission.id)
        .join(Assignment, Assignment.id == Submission.assignment_id)
        .filter(Assignment.class_id == class_id)
        .subquery()
    )
    students = (
        db.query(User.id, User.name, User.student_no, User.account, func.sum(attempts.c.score), func.sum(attempts.c.count))
        .select_from(User)
        .outerjoin(attempts, attempts.c.student_id == User.id)
        .filter(User.class_id == class_id, User.role == "student")
        .group_by(User.id, User.name, User.student_no, User.account)
        .order_by(User.student_no)
    )
    return [
        {"id": user_id, "name": name, "student_no": number or account,
         "total_score": round(total or 0.0, 2), "submission_count": int(count or 0)}
        for user_id, name, number, account, total, count in students
    ]
