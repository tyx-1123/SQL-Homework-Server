"""Class-specific publication and individual deadlines, in local teaching time."""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, ValidationError
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import class_scope, require_course_user, require_teacher, require_room
from ..models import AuditEvent, ClassRoom, Project, ProjectPeriod, User
from ..services import project_rubric, rubric_import
from ..services.project_document import MAX_DOCUMENT, read_practice_document
from .projects import word_download

router = APIRouter(prefix="/project-periods", tags=["projects"])


def local_time(value):
    if value.tzinfo is not None:
        raise HTTPException(422, "请使用本地教学时间")
    return value.replace(microsecond=0)


@router.get("/rubric/default")
def default_rubric(teacher: User = Depends(require_teacher)):
    return {"items": project_rubric.default_items()}


@router.post("/rubric/extract")
def extract_rubric(file: UploadFile = File(...), teacher: User = Depends(require_teacher)):
    try:
        return rubric_import.extract(file.filename, file.file.read(rubric_import.MAX_BYTES + 1))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


class RubricUpdate(BaseModel):
    rubric: project_rubric.Rubric | None


@router.put("/{key}/rubric")
def update_rubric(key: str, payload: RubricUpdate, teacher: User = Depends(require_teacher),
                  db: Session = Depends(get_db)):
    period = db.get(ProjectPeriod, key, with_for_update=True)
    if not period or period.format != "practice":
        raise HTTPException(404, "找不到发布批次")
    require_room(db, teacher, period.class_id)
    previous = period.rubric
    period.rubric = payload.rubric.model_dump() if payload.rubric else None
    db.add(AuditEvent(actor=teacher.id, action="update_period_rubric", target=key,
                      details={"before": previous, "after": period.rubric}))
    db.commit()
    return {"rubric": period.rubric, "maxScore": project_rubric.maximum(period.rubric)}


@router.post("")
def publish(name: str = Form(..., max_length=100), class_id: str = Form(..., alias="classId"),
            start: datetime = Form(...), deadline: datetime = Form(...),
            rubric: str | None = Form(None, max_length=60000),
            extra_class_ids: list[str] = Form([], alias="extraClassIds"),
            format: Literal["practice"] = Form("practice"), attempts: int = Form(2, ge=1, le=2),
            template: UploadFile | None = File(None), teacher: User = Depends(require_teacher),
            db: Session = Depends(get_db)):
    try:
        rules = project_rubric.Rubric.model_validate_json(rubric).model_dump() if rubric else None
    except ValidationError as exc:
        raise HTTPException(422, "请填写 1 至 40 个名称不重复的评分项，每项为 1 至 100 的整数分值") from exc
    class_ids = list(dict.fromkeys([class_id, *extra_class_ids]))
    if len(class_ids) > 50:
        raise HTTPException(422, "一次最多发布到 50 个班级")
    rooms = (db.query(ClassRoom.id)
             .filter(ClassRoom.id.in_(class_ids), ClassRoom.teacher_id == teacher.id)
             .order_by(ClassRoom.id).with_for_update().all())
    if len(rooms) != len(class_ids):
        raise HTTPException(403, "只能向自己负责的班级发布大作业")
    start, deadline = local_time(start), local_time(deadline)
    if not name.strip() or deadline <= max(start, datetime.now()):
        raise HTTPException(422, "请填写名称，截止时间应晚于当前时间和开始时间")
    content = None
    if template:
        content = template.file.read(MAX_DOCUMENT + 1)
        if not (template.filename or "").lower().endswith(".docx") or not 0 < len(content) <= MAX_DOCUMENT:
            raise HTTPException(422, "请上传不超过 15 MB 的 Word 模板")
        try:
            read_practice_document(content)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    periods = [ProjectPeriod(name=name.strip(), class_id=room_id, start=start, deadline=deadline,
                             format=format, attempts=attempts, template=content, rubric=rules) for room_id in class_ids]
    try:
        # Flush separately so a large Word template is sent once per insert, within one transaction.
        for period in periods:
            db.add(period)
            db.flush()
            db.add(AuditEvent(actor=teacher.id, action="publish_period", target=period.id))
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "所选班级已有同名大作业，请在标题中注明学期或更换班级") from exc
    return {"id": periods[0].id}


@router.get("")
def periods(user: User = Depends(require_course_user), db: Session = Depends(get_db)):
    student = user.role == "student"
    scope = ProjectPeriod.class_id == user.class_id if student else class_scope(db, user, ProjectPeriod.class_id)
    rows = (db.query(ProjectPeriod, ClassRoom.name, ProjectPeriod.template.isnot(None))
            .join(ClassRoom, ClassRoom.id == ProjectPeriod.class_id)
            .filter(scope, ProjectPeriod.format == "practice").order_by(ProjectPeriod.start.desc(), ProjectPeriod.id))
    if not student:
        # Count current classmates once per period, matching the roster even after transfers.
        enrolled = (db.query(func.count(User.id))
                    .filter(User.class_id == ProjectPeriod.class_id, User.role == "student")
                    .correlate(ProjectPeriod).scalar_subquery())
        submitted = (db.query(func.count(Project.student_id.distinct()))
                     .join(User, User.id == Project.student_id)
                     .filter(Project.period_id == ProjectPeriod.id, User.role == "student",
                             User.class_id == ProjectPeriod.class_id)
                     .correlate(ProjectPeriod).scalar_subquery())
        rows = rows.add_columns(enrolled, submitted)
    result = []
    now = datetime.now().isoformat()
    for period, room, template, *counts in rows:
        deadline = period.extensions.get(user.id, period.deadline.isoformat())
        result.append(dict(id=period.id, name=period.name, className=room, classId=period.class_id,
                           format=period.format, attempts=period.attempts, hasTemplate=bool(template),
                           rubric=period.rubric, maxScore=project_rubric.maximum(period.rubric),
                           start=period.start.isoformat(), deadline=deadline,
                           phase="upcoming" if now < period.start.isoformat() else
                           "closed" if now > deadline else "open"))
        if counts:
            result[-1].update(studentCount=counts[0], submittedCount=counts[1])
    return result


@router.get("/{key}/template")
def download(key: str, user: User = Depends(require_course_user), db: Session = Depends(get_db)):
    period = db.get(ProjectPeriod, key)
    if not period or period.format != "practice" or (user.role == "student" and user.class_id != period.class_id):
        raise HTTPException(404, "找不到发布批次")
    if user.role == "teacher":
        require_room(db, user, period.class_id)
    if not period.template:
        raise HTTPException(404, "未附模板")
    return word_download(period.template, "template-" + key)


@router.get("/{key}/roster")
def roster(key: str, teacher: User = Depends(require_teacher), db: Session = Depends(get_db)):
    period = db.get(ProjectPeriod, key)
    if not period or period.format != "practice":
        raise HTTPException(404, "找不到发布批次")
    require_room(db, teacher, period.class_id)
    counts = dict(db.query(Project.student_id, func.count()).filter_by(period_id=key)
                  .group_by(Project.student_id).all())
    return [dict(id=u.id, name=u.name, studentNo=u.student_no, count=counts.get(u.id, 0),
                 deadline=period.extensions.get(u.id, period.deadline.isoformat()))
            for u in db.query(User).filter_by(class_id=period.class_id, role="student").order_by(User.student_no)]


class Extension(BaseModel):
    deadline: datetime


@router.put("/{key}/extensions/{student_id}")
def extend(key: str, student_id: str, body: Extension, teacher: User = Depends(require_teacher),
           db: Session = Depends(get_db)):
    period = db.get(ProjectPeriod, key, with_for_update=True)
    if not period or period.format != "practice":
        raise HTTPException(404, "找不到发布批次")
    require_room(db, teacher, period.class_id)
    if not db.query(User.id).filter_by(id=student_id, class_id=period.class_id, role="student").first():
        raise HTTPException(404, "学生不在该班级")
    deadline = local_time(body.deadline)
    previous = period.extensions.get(student_id, period.deadline.isoformat())
    if deadline <= max(datetime.fromisoformat(previous), datetime.now()):
        raise HTTPException(422, "补交截止时间应晚于原期限和当前时间")
    if db.query(Project).filter_by(period_id=key, student_id=student_id).count() >= period.attempts:
        raise HTTPException(409, "提交次数已用完，延期不增加提交次数")
    period.extensions = {**period.extensions, student_id: deadline.isoformat()}
    db.add(AuditEvent(actor=teacher.id, action="extend_period", target=key,
                      details=dict(student=student_id, before=previous, deadline=deadline.isoformat())))
    db.commit()
    return {"ok": True}
