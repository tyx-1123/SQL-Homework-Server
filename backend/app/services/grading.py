"""Run the LangGraph workflow and queue low scores for teacher review."""

from datetime import datetime, timedelta

from openai import APIConnectionError, InternalServerError, RateLimitError
from ..config import get_settings
from .model_budget import BudgetExceeded
from .jobs import snapshot

from ..database import SessionLocal
from ..models import Assignment, GradingStage, GradingTask, Submission, SystemSetting, User
from . import langgraph_flow, student_context


def process(task_id: str, owner: str | None = None) -> None:
    db = SessionLocal()
    try:
        task = db.get(GradingTask, task_id)
        if task is None or task.owner != owner:
            return
        submission = db.get(Submission, task.submission_id)
        if submission is None:
            raise langgraph_flow.FlowError("提交记录不存在")
        assignment = db.get(Assignment, submission.assignment_id)
        student = db.get(User, submission.student_id)
        if assignment is None or student is None:
            raise langgraph_flow.FlowError("作业或学生信息缺失")
        task.status = "running"
        submission.status = "grading"
        task.snapshot = data = task.snapshot or snapshot(assignment, db.get(SystemSetting, 1))
        pass_score = data.get("pass_score", 60)
        task.progress = "SQL 静态检查"
        db.commit()

        def progress(label):
            if owner:
                updated = db.query(GradingTask).filter_by(id=task_id, owner=owner, status="running").update(
                    {"progress": label}, synchronize_session=False)
                db.commit()
                if not updated:
                    raise RuntimeError("Task lease expired")

        result = langgraph_flow.run(
            submission.sql_text, data["requirement"], data["reference_image"],
            student_context.build(student.id, student.student_no),
            data["expected_result"], data["ignore_row_order"], data["reference_sql"],
            config={**(data.get("grading_config") or {}), "timeout_ms": data.get("sandbox_timeout_ms", 5000)},
            progress=progress, models=(data["model"], data["vision_model"]),
        )
        # Fence writes after slow model requests. A recovered or retried job owns its own output.
        db.refresh(task, with_for_update=True)
        if task.owner != owner or task.status != "running":
            return
        result["outputs"].update(version=data["version"], model=data["model"], rubric_version=data["rubric_version"])
        task.progress = "已完成"
        task.owner = None
        task.error = None
        db.query(GradingStage).filter(GradingStage.task_id == task.id).delete()
        for index, stage in enumerate(result["stages"]):
            db.add(GradingStage(task_id=task.id, sort_order=index, **stage))

        submission.reviewed_at = None
        submission.teacher_comment = None
        submission.score = result["score"]
        submission.status = "needs_review" if submission.score < max(60, pass_score) else result["status"]
        submission.ai_raw = result["outputs"]
        task.status = "done"
        task.finished_at = datetime.now()
        db.commit()
    except Exception as exc:  # noqa: BLE001 - 任务失败必须落库，前端才能看到原因
        db.rollback()
        try:
            task = db.get(GradingTask, task_id, populate_existing=True, with_for_update=True)
            if task and task.owner == owner:
                transient = isinstance(exc, (APIConnectionError, InternalServerError, RateLimitError,
                                             langgraph_flow.TransientError))
                retry = transient and task.attempts < min(5, get_settings().grading_max_attempts)
                task.status = "queued" if retry else "error"
                task.owner = None
                task.progress = "等待重试" if retry else "异常"
                task.available_at = datetime.now() + timedelta(seconds=10 * max(task.attempts, 1)) if retry else None
                task.error = str(exc) if isinstance(exc, BudgetExceeded) else f"判研服务异常 ({type(exc).__name__})，请教师检查后重试"
                task.finished_at = None if retry else datetime.now()
                submission = db.get(Submission, task.submission_id)
                if submission is not None:
                    submission.status = task.status
                db.commit()
        except Exception:
            db.rollback()
            raise
    finally:
        db.close()
