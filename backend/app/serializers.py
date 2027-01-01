from datetime import datetime

from sqlalchemy.orm import Session

from .models import Assignment, ClassRoom, ExportJob, GradingStage, GradingTask, Submission, User
from .services.feedback import display_feedback
from .services.submission_queries import published, student_status


def fmt(dt: datetime | None) -> str:
    return dt.strftime("%Y-%m-%d %H:%M") if dt else ""


def class_name(db: Session, class_id: str | None) -> str:
    if not class_id:
        return ""
    room = db.get(ClassRoom, class_id)
    return room.name if room else ""


def user_out(user: User, db: Session) -> dict:
    return {
        "platform_admin": user.platform_admin,
        "teacher_approved": user.teacher_approved,
        "class_id": user.class_id,
        "id": user.id,
        "name": user.name,
        "role": user.role,
        "student_no": user.student_no,
        "class_name": class_name(db, user.class_id),
    }


def assignment_out(
    assignment: Assignment, room_name: str, count: int, passed: int,
    latest_status: str | None, current_user_id: str | None,
) -> dict:
    return {
        "id": assignment.id,
        "title": assignment.title,
        "requirement": assignment.requirement,
        "reference_image": assignment.reference_image,
        "expected_result": assignment.expected_result if current_user_id is None else None,
        "has_expected_result": assignment.expected_result is not None,
        "grading_config": assignment.grading_config if current_user_id is None else None,
        "reference_sql": assignment.reference_sql if current_user_id is None else None,
        "has_reference_sql": bool(assignment.reference_sql),
        "ignore_row_order": assignment.ignore_row_order,
        "init_sql": assignment.init_sql,
        "class_id": assignment.class_id,
        "class_name": room_name,
        "deadline": assignment.deadline,
        "status": assignment.status,
        "submitted": latest_status is not None,
        "my_status": latest_status,
        "submission_count": count,
        "pass_rate": passed / count if count else 0.0,
        "created_at": fmt(assignment.created_at),
    }


def submission_out(
    submission: Submission,
    assignment: Assignment | None,
    student: User | None,
    room_name: str,
    stages: list[GradingStage],
    *, student_view: bool = False,
) -> dict:
    visible = not student_view or published(submission)
    return {
        "id": submission.id,
        "assignment_id": submission.assignment_id,
        "assignment_title": assignment.title if assignment else "",
        "student_id": submission.student_id,
        "student_name": student.name if student else "",
        "student_no": (student.student_no or "") if student else "",
        "class_name": room_name,
        "sql_text": submission.sql_text,
        "submitted_at": fmt(submission.submitted_at),
        "status": student_status(submission) if student_view else submission.status,
        "published": published(submission),
        "score": submission.score if visible else None,
        "stages": [stage_out(item, student_view) for item in stages] if visible else [],
        "teacher_comment": submission.teacher_comment if visible else None,
        "ai_raw": (public_report(submission.ai_raw) if student_view else submission.ai_raw) if visible else None,
        "file_name": submission.file_name,
    }


def public_report(raw):
    if not isinstance(raw, dict):
        return None
    keys = ("score_total", "score_before_cap", "score_weights", "score_breakdown", "review_score_cap",
            "image_verdict", "comparison_source", "tests_passed", "tests_total", "version", "quality_points")
    return {key: raw[key] for key in keys if key in raw}


def stage_out(stage: GradingStage, student_view=False) -> dict:
    return display_feedback(stage.stage, stage.ok, stage.report, student_view)


def task_out(task: GradingTask, submission: Submission, stages: list[GradingStage], student_view=False) -> dict:
    visible = not student_view or published(submission)
    done = visible and task.status == "done"
    return {
        "task_id": task.id,
        "progress": task.progress,
        "submission_id": task.submission_id,
        "submission_status": student_status(submission) if student_view else submission.status,
        "status": task.status,
        "score": submission.score if done else None,
        "outputs": (public_report(submission.ai_raw) if student_view else submission.ai_raw) if done else None,
        "stages": [stage_out(item, student_view) for item in stages] if visible else [],
        "error": "判研异常，请联系教师重试" if student_view and task.error else task.error,
    }


def export_out(job: ExportJob, download_url: str | None = None) -> dict:
    return {
        "job_id": job.id,
        "scope": job.scope,
        "content": job.content,
        "format": job.format,
        "status": job.status,
        "progress": job.progress,
        "file_url": download_url,
        "created_at": fmt(job.created_at),
    }
