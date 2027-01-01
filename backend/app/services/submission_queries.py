"""提交记录、批阅和成绩导出共用的查询。"""

from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, load_only

from ..deps import require_assignment
from ..models import Assignment, ClassRoom, GradingStage, GradingTask, Project, Submission, SystemSetting, User


FINAL = ("passed", "failed_sql", "failed_requirement", "failed_execution", "failed_image", "failed_review")
NEWEST_FIRST = (Submission.submitted_at.desc(), Submission.id.desc())
CONFIRMED_SCORE = case((Submission.status.in_(FINAL), Submission.score))
# Machine verdicts remain available to teachers. Students see the same pending
# status for every completed attempt until that specific attempt is reviewed.
PENDING_REVIEW = (Submission.status == "needs_review") | (
    Submission.status.in_(FINAL) & Submission.reviewed_at.is_(None))
STUDENT_STATUS = case((PENDING_REVIEW, "needs_review"), else_=Submission.status)


def published(submission: Submission) -> bool:
    return submission.reviewed_at is not None and submission.status in FINAL


def student_status(submission: Submission) -> str:
    if submission.status in FINAL and not published(submission):
        return "needs_review"
    return submission.status


def check_daily_limit(db: Session, student_id: str):
    """调用方已锁定账号、排除同一请求的网络重试。整份大作业计一次。"""
    settings = db.get(SystemSetting, 1)
    limit = settings.max_submissions_per_day if settings else 5
    start = date.today()
    end = start + timedelta(days=1)
    count = sum(db.query(model.id).filter(model.student_id == student_id, stamp >= start, stamp < end).count()
                for model, stamp in ((Submission, Submission.submitted_at), (Project, Project.created_at)))
    if count >= limit:
        raise HTTPException(429, f"今日提交次数已达上限（{limit} 次）")
    return settings


def latest_submissions(db: Session, *, assignment_ids=None, student_id=None, include_grade=False):
    """按学生、作业取最后一次提交。状态和分页条件只能应用于外层查询。"""
    group = (Submission.assignment_id, Submission.student_id)
    ranked = db.query(
        Submission.id.label("id"),
        func.count().over(partition_by=group).label("submission_count"),
        func.row_number().over(partition_by=group, order_by=NEWEST_FIRST).label("position"),
    )
    if assignment_ids is not None:
        ranked = ranked.filter(Submission.assignment_id.in_(assignment_ids))
    if student_id is not None:
        ranked = ranked.filter(Submission.student_id == student_id)
    if include_grade:
        ranked = ranked.add_columns(CONFIRMED_SCORE.label("final_score"))
    rows = ranked.subquery()
    return select(rows).where(rows.c.position == 1).subquery()


def require_latest(db: Session, submission: Submission, teacher: User, *, for_update=False) -> int:
    require_assignment(db, teacher, submission.assignment_id)
    if for_update:
        # 与学生提交共用账号锁，避免检查通过后又插入新版本。
        db.query(User.id).filter(User.id == submission.student_id).with_for_update().one()
    latest = latest_submissions(db, assignment_ids=[submission.assignment_id], student_id=submission.student_id)
    current = db.execute(select(latest)).one_or_none()
    if current is None or current.id != submission.id:
        raise HTTPException(409, "该学生已有更新的提交，请返回批阅列表刷新")
    if for_update:
        db.refresh(submission, with_for_update=True)
    return current.submission_count


def confirmed_scores(db: Session):
    latest = latest_submissions(db)
    return (
        db.query(Submission.student_id, Submission.assignment_id, Submission.score,
                 case((Submission.status == "passed", 1), else_=0).label("passed"))
        .join(latest, latest.c.id == Submission.id)
        .filter(Submission.status.in_(FINAL), Submission.score.isnot(None))
    )


def submission_rows(db: Session):
    return (
        db.query(Submission, Assignment, User, ClassRoom.name)
        .select_from(Submission)
        .join(Assignment, Assignment.id == Submission.assignment_id)
        .join(User, User.id == Submission.student_id)
        .join(ClassRoom, ClassRoom.id == Assignment.class_id)
        .options(load_only(Assignment.title), load_only(User.name, User.student_no))
    )


def latest_stages(db: Session, submission_ids: list[str], task_ids: dict | None = None) -> dict[str, list[GradingStage]]:
    if not submission_ids:
        return {}
    latest_task = (
        select(GradingTask.id)
        .where(GradingTask.submission_id == Submission.id)
        .order_by(GradingTask.created_at.desc(), GradingTask.id.desc())
        .limit(1)
        .correlate(Submission)
        .scalar_subquery()
    )
    rows = (
        db.query(Submission.id, GradingTask.id, GradingStage)
        .select_from(Submission)
        .outerjoin(GradingTask, GradingTask.id == latest_task)
        .outerjoin(GradingStage, GradingStage.task_id == GradingTask.id)
        .filter(Submission.id.in_(submission_ids))
        .order_by(GradingStage.sort_order, GradingStage.id)
    )
    grouped: dict[str, list[GradingStage]] = {}
    for submission_id, task_id, stage in rows:
        if task_ids is not None:
            task_ids[submission_id] = task_id
        if stage is not None:
            grouped.setdefault(submission_id, []).append(stage)
    return grouped
