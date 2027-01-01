"""Shared project version ordering for lists, downloads and exports."""
from sqlalchemy import func

from ..deps import class_scope
from ..models import ClassRoom, Project, User

ORDER = (Project.created_at.desc(), Project.id.desc())
MAX_SUBMISSIONS = 2


def ranked_projects(db, *filters):
    group = (Project.student_id, Project.class_id, Project.period_id)
    return (db.query(Project.id, func.count().over(partition_by=group).label("total"),
                     func.row_number().over(partition_by=group, order_by=ORDER).label("pos"))
            .filter(*filters).subquery())


def summary(job: Project, student: User, room: str, count: int, *, teacher=False):
    visible = teacher or bool(job.review)
    pending = not visible and job.status in ("passed", "needs_review")
    return {"id": job.id, "studentName": student.name, "studentNo": student.student_no,
            "className": room, "title": job.title, "status": "needs_review" if pending else job.status,
            "score": job.score if visible else None,
            "submittedAt": job.created_at.strftime("%Y-%m-%d %H:%M:%S"), "submissionCount": count,
            "submissionLimit": job.snapshot.get("limit", MAX_SUBMISSIONS), "periodId": job.period_id,
            "periodName": job.snapshot.get("periodName"), "classId": job.class_id,
            "published": bool(job.review), "attempts": job.attempts,
            "maxScore": job.snapshot.get("maxScore", 100),
            "progress": None if pending or (teacher and job.status == "error") else job.progress,
            "questionCount": job.snapshot["count"]}


def export_projects(db, teacher, scope, ids):
    """Only rank attempts inside the requester's classrooms. Pick versions before filtering IDs."""
    filters = [class_scope(db, teacher, Project.class_id)]
    if scope == "period":
        filters.append(Project.period_id.in_(ids))
    elif scope == "class":
        filters.append(Project.class_id.in_(ids))
    elif scope not in ("term", "project"):
        raise ValueError("不支持的大作业导出范围")
    ranked = ranked_projects(db, *filters)
    rows = (db.query(Project, User, ClassRoom.name, ranked.c.total)
            .join(ranked, ranked.c.id == Project.id)
            .join(User, User.id == Project.student_id)
            .join(ClassRoom, ClassRoom.id == Project.class_id)
            .filter(ranked.c.pos == 1))
    if scope == "project":
        rows = rows.filter(Project.id.in_(ids))
    return rows
