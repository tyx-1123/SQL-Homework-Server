from datetime import datetime
from pathlib import Path
from uuid import uuid4

import sqlparse

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import case, func, literal, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..config import get_settings
from ..deps import class_scope, require_room, require_course_user, require_teacher
from ..models import Assignment, AuditEvent, ClassRoom, Submission, User
from ..schemas import AssignmentIn, AssignmentOut, CamelModel
from ..serializers import assignment_out
from ..services.reference_ocr import extract_table
from ..services.result_comparison import validate_result
from ..services.reference_sql import preview_reference_sql
from ..services.submission_queries import NEWEST_FIRST, STUDENT_STATUS

router = APIRouter(prefix="/assignments", tags=["assignments"])


class ReferenceSqlPreviewIn(CamelModel):
    sql: str
    fixtures: list[str] = []


def _preview_sql(sql: str) -> dict:
    try:
        return preview_reference_sql(sql)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/reference-image")
async def upload_reference_image(
    file: UploadFile = File(...),
    admin: User = Depends(require_teacher),
):
    allowed = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
    if file.content_type not in allowed:
        raise HTTPException(status_code=422, detail="仅支持 PNG、JPG、WEBP 图片")
    content = await file.read(10 * 1024 * 1024 + 1)
    if not content:
        raise HTTPException(status_code=422, detail="图片为空")
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="图片不能超过 10 MB")
    signatures = {
        "image/png": content.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/jpeg": content.startswith(b"\xff\xd8\xff"),
        "image/webp": content.startswith(b"RIFF") and content[8:12] == b"WEBP",
    }
    if not signatures[file.content_type]:
        raise HTTPException(status_code=422, detail="图片内容与格式不符")
    directory = Path(get_settings().uploads_dir) / "reference"
    directory.mkdir(parents=True, exist_ok=True)
    name = uuid4().hex + allowed[file.content_type]
    (directory / name).write_bytes(content)
    return {"url": "/uploads/reference/" + name}


@router.post("/reference-image/extract")
def extract_reference_image(
    reference_image: str,
    admin: User = Depends(require_teacher),
):
    prefix = "/uploads/reference/"
    if not reference_image.startswith(prefix) or Path(reference_image).name != reference_image[len(prefix):]:
        raise HTTPException(status_code=422, detail="请先上传本地参考图")
    path = Path(get_settings().uploads_dir) / "reference" / Path(reference_image).name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="参考图不存在")
    try:
        return extract_table(path)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="图片识别暂不可用，请手动填写预期结果表格") from exc


@router.post("/reference-sql/preview")
def preview_reference_sql_result(
    payload: ReferenceSqlPreviewIn,
    admin: User = Depends(require_teacher),
):
    previews = [_preview_sql(script) for script in _check_fixtures(payload.sql, payload.fixtures)]
    return {**previews[0], "tested": len(previews)}


def _check_fixtures(sql: str, fixtures: list[str]) -> list[str]:
    if not fixtures:
        return [sql]
    statements = sqlparse.parse(sql)
    if len(fixtures) > 5 or len(statements) != 1 or statements[0].get_type() != "SELECT":
        raise HTTPException(422, "隐藏用例须配合单条 SELECT 标准答案，最多 5 组")
    if any(not seed.strip() or len(seed) > 40000 for seed in fixtures):
        raise HTTPException(422, "每组初始化脚本需填写 1 至 40000 个字符")
    return [seed.rstrip().rstrip(";") + "\n;\n" + sql for seed in fixtures]


def _assignment_query(db: Session, student_id: str | None):
    # 学生只统计本人提交。用最近一次状态和计数代替整批 SQL 正文与判研报告。
    condition = Submission.assignment_id == Assignment.id
    latest_status = literal(None)
    passed = func.count(case((Submission.status == "passed", 1)))
    if student_id is not None:
        condition &= Submission.student_id == student_id
        passed = literal(0)
        latest_status = (
            select(STUDENT_STATUS)
            .where(condition)
            .order_by(*NEWEST_FIRST)
            .limit(1)
            .correlate(Assignment)
            .scalar_subquery()
        )
    return (
        db.query(Assignment, ClassRoom.name, func.count(Submission.id), passed, latest_status)
        .select_from(Assignment)
        .join(ClassRoom, ClassRoom.id == Assignment.class_id)
        .outerjoin(Submission, condition)
        .group_by(Assignment.id, ClassRoom.name)
    )


@router.get("", response_model=list[AssignmentOut])
def list_assignments(
    status: str | None = None,
    class_id: str | None = Query(None, alias="classId"),
    keyword: str | None = None,
    user: User = Depends(require_course_user),
    db: Session = Depends(get_db),
):
    student_id = user.id if user.role == "student" else None
    query = _assignment_query(db, student_id)
    if user.role == "teacher":
        query = query.filter(class_scope(db, user, Assignment.class_id))
        if class_id:
            query = query.filter(Assignment.class_id == class_id)
    else:
        if not user.class_id:
            return []
        query = query.filter(Assignment.class_id == user.class_id)
    if status:
        query = query.filter(Assignment.status == status)
    if keyword:
        query = query.filter(Assignment.title.like(f"%{keyword}%"))

    return [
        assignment_out(*row, student_id)
        for row in query.order_by(Assignment.created_at.desc())
    ]


@router.get("/{assignment_id}", response_model=AssignmentOut)
def get_assignment(
    assignment_id: str,
    user: User = Depends(require_course_user),
    db: Session = Depends(get_db),
):
    student_id = user.id if user.role == "student" else None
    row = _assignment_query(db, student_id).filter(Assignment.id == assignment_id).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="作业不存在")
    if student_id is not None and row.Assignment.class_id != user.class_id:
        raise HTTPException(status_code=403, detail="无权查看该作业")
    if user.role == "teacher":
        require_room(db, user, row.Assignment.class_id)
    return assignment_out(*row, student_id)


def _save_assignment(db: Session, assignment: Assignment, payload: AssignmentIn, admin: User,
                     *, commit=True, validate_sql=True) -> dict:
    if len((payload.init_sql or "").encode()) > 65535 or len(payload.requirement.encode()) > 65535:
        raise HTTPException(422, "题目要求或初始脚本超过 65535 字节")
    if payload.deadline:
        try:
            datetime.strptime(payload.deadline, "%Y-%m-%d %H:%M")
        except ValueError as exc:
            raise HTTPException(422, "截止时间请按 YYYY-MM-DD HH:MM 填写") from exc
    if db.get(ClassRoom, payload.class_id) is None:
        raise HTTPException(status_code=422, detail="班级不存在")
    require_room(db, admin, payload.class_id)
    values = payload.model_dump()
    try:
        values["expected_result"] = validate_result(values["expected_result"])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    sql = (payload.reference_sql or "").strip() or None
    fixtures = (values["grading_config"] or {}).get("fixtures", [])
    previous = (assignment.grading_config or {}).get("fixtures", [])
    scripts = _check_fixtures(sql or "", fixtures)
    if sql and validate_sql and (sql != assignment.reference_sql or fixtures != previous):
        for script in scripts:
            _preview_sql(script)
    values["reference_sql"] = sql
    for field, value in values.items():
        setattr(assignment, field, value)
    action = "update_assignment" if assignment.id else "create_assignment"
    db.add(assignment)
    db.flush()
    db.add(AuditEvent(actor=admin.id, action=action, target=assignment.id, details={"class": assignment.class_id}))
    if commit:
        db.commit()
    row = _assignment_query(db, None).filter(Assignment.id == assignment.id).one()
    return assignment_out(*row, None)


@router.post("", response_model=AssignmentOut)
def create_assignment(
    payload: AssignmentIn,
    admin: User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    return _save_assignment(db, Assignment(created_by=admin.id), payload, admin)


class BatchAssignment(CamelModel):
    assignment: AssignmentIn
    class_ids: list[str]


@router.post("/batch", response_model=list[AssignmentOut])
def batch_create(payload: BatchAssignment, admin: User = Depends(require_teacher), db: Session = Depends(get_db)):
    ids = list(dict.fromkeys(payload.class_ids))
    if not 1 <= len(ids) <= 50:
        raise HTTPException(422, "请选择 1 至 50 个班级")
    results = [_save_assignment(db, Assignment(created_by=admin.id),
                                payload.assignment.model_copy(update={"class_id": room}),
                                admin, commit=False, validate_sql=index == 0)
               for index, room in enumerate(ids)]
    db.commit()
    return results


@router.patch("/{assignment_id}", response_model=AssignmentOut)
def update_assignment(
    assignment_id: str,
    payload: AssignmentIn,
    admin: User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    assignment = db.get(Assignment, assignment_id)
    if assignment is None:
        raise HTTPException(status_code=404, detail="作业不存在")
    require_room(db, admin, assignment.class_id)
    return _save_assignment(db, assignment, payload, admin)


@router.post("/{assignment_id}/publish")
def publish_assignment(
    assignment_id: str,
    admin: User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    assignment = db.get(Assignment, assignment_id)
    if assignment is None:
        raise HTTPException(status_code=404, detail="作业不存在")
    require_room(db, admin, assignment.class_id)
    assignment.status = "open"
    db.add(AuditEvent(actor=admin.id, action="publish", target=assignment.id))
    db.commit()
    return {"ok": True}
