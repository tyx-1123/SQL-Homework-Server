from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import class_scope, require_course_user, require_teacher
from ..models import Assignment, AuditEvent, Submission, SystemSetting, User
from ..services import langgraph_flow
from ..services.jobs import enqueue
from ..schemas import PageOut, ReviewIn, SubmissionIn, SubmissionOut
from ..serializers import class_name, submission_out
from ..services.submission_queries import (
    NEWEST_FIRST, PENDING_REVIEW, STUDENT_STATUS, confirmed_scores, check_daily_limit, latest_stages,
    latest_submissions, require_latest, submission_rows,
)

router = APIRouter(prefix="/submissions", tags=["submissions"])


def _attempts(db: Session, student_id: str, assignment_id: str):
    return (
        db.query(func.count(Submission.id), func.max(Submission.submitted_at), func.now(6))
        .filter(Submission.student_id == student_id, Submission.assignment_id == assignment_id).one()
    )


def _serialize(db: Session, rows, user: User) -> list[dict]:
    tasks = {}
    stages = latest_stages(db, [submission.id for submission, *_ in rows], tasks)
    return [
        {**submission_out(submission, assignment, student, room, stages.get(submission.id, []),
                          student_view=user.role == "student"), "task_id": tasks.get(submission.id),
         "submission_count": counts[0] if counts else None}
        for submission, assignment, student, room, *counts in rows
    ]


@router.post("", response_model=SubmissionOut)
def create_submission(
    payload: SubmissionIn,
    user: User = Depends(require_course_user),
    db: Session = Depends(get_db),
):
    if user.role != "student":
        raise HTTPException(status_code=403, detail="只有学生可以提交作业")
    # Serialize quota checks and idempotent retries for the same account.
    db.query(User.id).filter(User.id == user.id).with_for_update().one()
    if payload.request_id:
        previous = (submission_rows(db)
                    .filter(Submission.student_id == user.id, Submission.request_id == payload.request_id)
                    .one_or_none())
        if previous:
            old = previous.Submission
            if (old.assignment_id, old.sql_text) != (payload.assignment_id, payload.sql_text):
                raise HTTPException(409, "请求标识已用于另一份作业")
            count, _, _ = _attempts(db, user.id, old.assignment_id)
            return {**_serialize(db, [previous], user)[0], "submission_count": count}
    if not langgraph_flow.is_configured():
        raise HTTPException(503, "判研服务尚未配置，未扣减提交次数")
    if not payload.sql_text.strip():
        raise HTTPException(status_code=422, detail="SQL 为空，无法提交")
    if len(payload.sql_text.encode("utf-8")) > 500_000:
        raise HTTPException(status_code=413, detail="提交内容不能超过 500 KB")
    assignment = db.get(Assignment, payload.assignment_id)
    if assignment is None:
        raise HTTPException(status_code=404, detail="作业不存在")
    if assignment.class_id != user.class_id:
        raise HTTPException(status_code=403, detail="无权提交该作业")
    if not (assignment.reference_sql or assignment.reference_image or assignment.expected_result):
        raise HTTPException(status_code=422, detail="教师尚未配置标准 SQL、预期结果表格或参考图，暂不能提交判研")
    if assignment.status != "open":
        raise HTTPException(status_code=400, detail="作业已截止")
    if assignment.deadline:
        try:
            deadline = datetime.strptime(assignment.deadline, "%Y-%m-%d %H:%M")
            if datetime.now() > deadline:
                raise HTTPException(status_code=400, detail="作业已过截止时间")
        except ValueError as exc:
            raise HTTPException(422, "作业截止时间格式错误，请联系教师") from exc

    check_daily_limit(db, user.id)

    # 账号锁内读取上次时间和次数，同一时刻的连续提交也按受理顺序排列。
    count, previous_at, now = _attempts(db, user.id, assignment.id)
    submission = Submission(
        submitted_at=previous_at + timedelta(microseconds=1) if previous_at and previous_at >= now else now,
        assignment_id=assignment.id,
        student_id=user.id,
        sql_text=payload.sql_text,
        file_name=payload.file_name,
        request_id=payload.request_id,
        status="queued",
    )
    db.add(submission)
    db.flush()
    task = enqueue(db, submission, assignment)
    db.commit()
    return {**submission_out(submission, assignment, user, class_name(db, assignment.class_id), [], student_view=True),
            "task_id": task.id, "submission_count": count + 1}


@router.get("/scores/mine")
def student_scores(user: User = Depends(require_course_user), db: Session = Depends(get_db)):
    best = confirmed_scores(db).filter(
        Submission.student_id == user.id, Submission.reviewed_at.isnot(None)).subquery()
    rows = (db.query(Assignment.id, best.c.score, best.c.passed)
            .outerjoin(best, best.c.assignment_id == Assignment.id)
            .filter(Assignment.class_id == user.class_id))
    return {key: {"score": score, "passed": bool(passed)} for key, score, passed in rows if score is not None}


@router.get("", response_model=PageOut[SubmissionOut] | list[SubmissionOut])
def list_submissions(
    assignment_id: str | None = Query(None, alias="assignmentId"),
    class_id: str | None = Query(None, alias="classId"),
    status: str | None = None,
    mine: bool = False,
    keyword: str = "",
    page: int = 1,
    page_size: int = Query(20, alias="pageSize"),
    user: User = Depends(require_course_user),
    db: Session = Depends(get_db),
):
    query = submission_rows(db)
    if user.role == "student" or mine:
        query = query.filter(Submission.student_id == user.id)
        if assignment_id:
            query = query.filter(Submission.assignment_id == assignment_id)
    else:
        latest = latest_submissions(db, assignment_ids=[assignment_id] if assignment_id else None)
        query = query.filter(class_scope(db, user, Assignment.class_id)).join(latest, latest.c.id == Submission.id).add_columns(latest.c.submission_count)
    if class_id:
        query = query.filter(Assignment.class_id == class_id)
    if status:
        if user.role == "student":
            query = query.filter(STUDENT_STATUS == status)
        elif status == "unpublished":
            query = query.filter(PENDING_REVIEW)
        else:
            query = query.filter(Submission.status == status)
    if keyword.strip():
        term = f"%{keyword.strip()}%"
        query = query.filter(or_(User.name.like(term), User.student_no.like(term), Assignment.title.like(term)))

    query = query.order_by(*NEWEST_FIRST)
    if mine:
        return _serialize(db, query.all(), user)

    total = query.order_by(None).with_entities(Submission.id).count()
    page = max(page, 1)
    page_size = min(max(page_size, 1), 200)
    items = query.offset((page - 1) * page_size).limit(page_size).all()
    return {"list": _serialize(db, items, user), "total": total, "page": page, "pageSize": page_size}


@router.get("/{submission_id}", response_model=SubmissionOut)
def get_submission(
    submission_id: str,
    user: User = Depends(require_course_user),
    db: Session = Depends(get_db),
):
    row = submission_rows(db).filter(Submission.id == submission_id).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="提交记录不存在")
    if user.role == "student" and row.Submission.student_id != user.id:
        raise HTTPException(status_code=403, detail="无权查看该提交")
    count = require_latest(db, row.Submission, user) if user.role == "teacher" else None
    return {**_serialize(db, [row], user)[0], "submission_count": count}


@router.patch("/{submission_id}/review", response_model=SubmissionOut)
def review_submission(
    submission_id: str,
    payload: ReviewIn,
    admin: User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    row = submission_rows(db).filter(Submission.id == submission_id).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="提交记录不存在")
    submission, assignment, student, room = row
    count = require_latest(db, submission, admin, for_update=True)
    if submission.status in ("queued", "grading"):
        raise HTTPException(409, "判研尚未完成")
    before = submission.score
    settings = db.get(SystemSetting, 1)
    pass_score = max(60, settings.pass_score if settings else 60)
    stages = latest_stages(db, [submission_id]).get(submission_id, [])
    failed = {stage.stage for stage in stages if not stage.ok}
    requirement_failed = "requirement" in failed
    report = submission.ai_raw if isinstance(submission.ai_raw, dict) else {}
    suggested = report.get("score_total")
    lowered = any(isinstance(value, (float, int)) and payload.score < value for value in (before, suggested))
    if (lowered or report.get("missing_deduction_reason")) and not payload.comment.strip():
        raise HTTPException(422, "请在教师批注中说明扣分原因或复核依据")
    if requirement_failed and payload.score >= 60:
        raise HTTPException(status_code=422, detail="题目要求未满足，最终得分必须低于 60 分")
    if requirement_failed and payload.status not in (None, "failed_requirement"):
        raise HTTPException(status_code=422, detail="题目要求未满足，状态必须保持为不符合题目")
    if payload.status == "passed" and payload.score < pass_score:
        raise HTTPException(status_code=422, detail=f"低于及格线 {pass_score} 分，不能标记为通过")
    submission.score = payload.score
    submission.teacher_comment = payload.comment
    if payload.status:
        submission.status = payload.status
    elif payload.score >= pass_score:
        submission.status = "passed"
    elif requirement_failed:
        submission.status = "failed_requirement"
    elif "sql_audit" in failed:
        submission.status = "failed_sql"
    elif "execution" in failed:
        submission.status = "failed_execution"
    elif "image_match" in failed and report.get("image_verdict") != "unknown":
        submission.status = "failed_image"
    else:
        submission.status = "failed_review"
    submission.reviewed_at = datetime.now()
    db.add(AuditEvent(actor=admin.id, action="review", target=submission.id,
                      details={"before": before, "after": payload.score, "status": submission.status}))
    db.commit()
    return {**submission_out(submission, assignment, student, room, stages), "submission_count": count}
