from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_, and_
from sqlalchemy.orm import Session, defer, load_only

from ..database import get_db
from ..deps import require_course_user, require_teacher
from ..services.jobs import enqueue
from ..services.submission_queries import require_latest
from ..models import Assignment, AuditEvent, GradingStage, GradingTask, Submission, User
from ..schemas import GradingTaskIn, GradingTaskOut
from ..serializers import task_out
from ..services import langgraph_flow

router = APIRouter(prefix="/grading/tasks", tags=["grading"])


def _task_result(db: Session, task: GradingTask, submission: Submission, user: User) -> dict:
    # worker 在完成时一次性提交阶段报告和分数。
    stages = []
    if task.status in ("done", "error"):
        stages = (
            db.query(GradingStage)
            .filter(GradingStage.task_id == task.id)
            .order_by(GradingStage.sort_order, GradingStage.id)
            .all()
        )
    result = task_out(task, submission, stages, student_view=user.role == "student")
    if task.status == "queued":
        result["ahead"] = db.query(GradingTask.id).filter(
            GradingTask.status == "queued",
            or_(GradingTask.created_at < task.created_at,
                and_(GradingTask.created_at == task.created_at, GradingTask.id < task.id))).count()
    return result


@router.post("", response_model=GradingTaskOut)
def create_task(
    payload: GradingTaskIn,
    user: User = Depends(require_course_user),
    db: Session = Depends(get_db),
):
    submission = db.get(Submission, payload.submission_id, with_for_update=user.role == "student")
    if submission is None:
        raise HTTPException(status_code=404, detail="提交记录不存在")
    if user.role == "student" and submission.student_id != user.id:
        raise HTTPException(status_code=403, detail="无权判研该提交")
    if user.role == "teacher":
        require_latest(db, submission, user, for_update=True)
    existing = (
        db.query(GradingTask)
        .filter(GradingTask.submission_id == submission.id)
        .order_by(GradingTask.created_at.desc(), GradingTask.id.desc())
        .first()
    )
    if existing:
        return _task_result(db, existing, submission, user)
    if submission.status != "queued":
        raise HTTPException(status_code=409, detail="该提交已有判研结果")
    assignment = db.get(Assignment, submission.assignment_id)
    if assignment is None or not (assignment.reference_sql or assignment.reference_image or assignment.expected_result):
        raise HTTPException(status_code=422, detail="教师尚未配置标准 SQL、预期结果表格或参考图，暂不能进行 AI 判研")
    if not langgraph_flow.is_configured():
        raise HTTPException(status_code=503, detail="LangGraph 判研尚未配置")

    task = enqueue(db, submission, assignment)
    db.commit()
    return _task_result(db, task, submission, user)


@router.post("/retry/{submission_id}", response_model=GradingTaskOut)
def retry(submission_id: str, admin: User = Depends(require_teacher), db: Session = Depends(get_db)):
    submission = db.get(Submission, submission_id)
    if not submission:
        raise HTTPException(404, "提交记录不存在")
    require_latest(db, submission, admin, for_update=True)
    if submission.status != "error" or submission.score is not None:
        raise HTTPException(409, "仅能重试未评分的异常提交")
    assignment = db.get(Assignment, submission.assignment_id)
    previous = db.query(GradingTask).filter_by(submission_id=submission_id).order_by(
        GradingTask.created_at.desc(), GradingTask.id.desc()).first()
    if not langgraph_flow.is_configured():
        raise HTTPException(503, "判研服务尚未配置")
    if not (previous and previous.snapshot) and not (
            assignment.reference_sql or assignment.expected_result or assignment.reference_image):
        raise HTTPException(422, "该作业已无有效评分依据")
    task = enqueue(db, submission, assignment, previous.snapshot if previous else None)
    db.add(AuditEvent(actor=admin.id, action="retry", target=submission_id, details={"task": task.id}))
    db.commit()
    return _task_result(db, task, submission, admin)


@router.get("/{task_id}", response_model=GradingTaskOut)
def get_task(
    task_id: str,
    user: User = Depends(require_course_user),
    db: Session = Depends(get_db),
):
    row = (
        db.query(GradingTask, Submission)
        .join(Submission, Submission.id == GradingTask.submission_id)
        .options(defer(GradingTask.snapshot), load_only(Submission.student_id, Submission.assignment_id,
                                                      Submission.status, Submission.reviewed_at,
                                                      Submission.score, Submission.ai_raw))
        .filter(GradingTask.id == task_id)
        .one_or_none()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="判研任务不存在")
    task, submission = row
    if user.role == "student" and submission.student_id != user.id:
        raise HTTPException(status_code=403, detail="无权查看该判研任务")
    if user.role == "teacher":
        require_latest(db, submission, user)
    return _task_result(db, task, submission, user)
