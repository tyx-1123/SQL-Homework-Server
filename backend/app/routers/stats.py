from datetime import date, datetime, timedelta

import requests

from fastapi import APIRouter, Depends
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import require_teacher, require_platform, class_scope
from ..config import get_settings
from ..services.submission_queries import FINAL, PENDING_REVIEW, confirmed_scores, latest_submissions
from ..models import Assignment, ClassRoom, GradingTask, ModelUsage, Project, Submission, User, WorkerStatus
from ..schemas import DashboardOut

router = APIRouter(prefix="/stats", tags=["stats"])

ERROR_LABELS = [
    ("failed_sql", "SQL 静态审查未通过"),
    ("failed_requirement", "不符合题目要求"),
    ("failed_execution", "SQL 执行失败"),
    ("failed_image", "结果不一致"),
    ("failed_review", "复核未通过"),
    ("error", "判研异常"),
    ("needs_review", "待老师查看"),
]


@router.get("/operations")
def operations(admin: User = Depends(require_platform), db: Session = Depends(get_db)):
    active, projects = db.query(func.sum(WorkerStatus.capacity), func.sum(WorkerStatus.project_capacity)).filter(
        WorkerStatus.heartbeat > datetime.now() - timedelta(seconds=45)).one()
    counts = dict(db.query(GradingTask.status, func.count()).group_by(GradingTask.status).all())
    project_counts = dict(db.query(Project.status, func.count()).filter(
        Project.status.in_(("queued", "running"))).group_by(Project.status).all())
    for status, n in project_counts.items():
        counts[status] = counts.get(status, 0) + n
    settings = get_settings()
    try:
        executor = requests.get(settings.executor_base_url.rstrip("/") + "/health", timeout=2).json().get("ok")
    except (requests.RequestException, ValueError):
        executor = False
    tokens = {}
    def add_usage(usage):
        if not isinstance(usage, dict):
            return
        for model, values in usage.items():
            item = tokens.setdefault(model, {"input": 0, "output": 0})
            item["input"] += values.get("input_tokens", 0)
            item["output"] += values.get("output_tokens", 0)
    for usage, in db.query(Submission.ai_raw["usage"]).filter(
            Submission.submitted_at >= date.today(), Submission.ai_raw.isnot(None)):
        add_usage(usage)
    for questions, chapters in db.query(Project.report["questions"], Project.report["chapters"]).filter(Project.created_at >= date.today()):
        for part in (questions or []) + (chapters or []):
            add_usage(part.get("usage"))
    usage = db.get(ModelUsage, date.today().isoformat())
    cost = (usage.cost if usage else 0) if settings.input_price_per_million or settings.output_price_per_million else None
    return {"calls": usage.calls if usage else 0, "callLimit": settings.model_daily_calls,
            "projectCapacity": int(projects or 0), "projectQueued": project_counts.get("queued", 0),
            "budget": settings.model_daily_budget, "estimatedCost": round(cost, 6) if cost is not None else None, "capacity": int(active or 0), "queued": counts.get("queued", 0),
            "running": counts.get("running", 0), "executor": bool(executor), "tokens": tokens}


@router.get("/topics")
def topics(admin: User = Depends(require_teacher), db: Session = Depends(get_db)):
    best = confirmed_scores(db).subquery()
    topic = func.coalesce(func.nullif(Assignment.grading_config["topic"].as_string(), ""), Assignment.title)
    rows = (db.query(ClassRoom.name, topic, func.count(), func.avg(best.c.score), func.sum(best.c.passed))
            .select_from(Assignment).join(best, best.c.assignment_id == Assignment.id)
            .join(ClassRoom, ClassRoom.id == Assignment.class_id)
            .join(User, (User.id == best.c.student_id) & (User.class_id == Assignment.class_id))
            .filter(class_scope(db, admin, Assignment.class_id)).group_by(ClassRoom.name, topic).order_by(ClassRoom.name))
    return [{"room": room, "topic": label, "count": n, "average": round(avg, 2), "passed": int(passed)}
            for room, label, n, avg, passed in rows]


@router.get("/dashboard", response_model=DashboardOut)
def dashboard(admin: User = Depends(require_teacher), db: Session = Depends(get_db)):
    scope = class_scope(db, admin, Assignment.class_id)
    visible = Submission.assignment_id.in_(db.query(Assignment.id).filter(scope))
    latest = latest_submissions(db)
    counts = dict(db.query(Submission.status, func.count()).join(latest, latest.c.id == Submission.id)
                  .filter(visible).group_by(Submission.status).all())
    pending = (db.query(Submission.id).join(latest, latest.c.id == Submission.id)
               .filter(visible, PENDING_REVIEW).count())
    today = date.today()
    start = today - timedelta(days=6)
    day = func.date(Submission.submitted_at)
    passed_count = func.count(case((Submission.status == "passed", 1)))
    total, passed_total = db.query(func.count(Submission.id), passed_count).filter(visible).one()
    daily = {
        key: (submitted, passed)
        for key, submitted, passed in db.query(day, func.count(), passed_count)
        .filter(visible, Submission.submitted_at >= start, Submission.submitted_at < today + timedelta(days=1))
        .group_by(day)
    }
    trend = []
    for offset in range(7):
        key = start + timedelta(days=offset)
        submitted, passed = daily.get(key, (0, 0))
        trend.append({"date": key.strftime("%m-%d"), "submitted": submitted, "passed": passed})

    buckets = [(0, 59), (60, 69), (70, 79), (80, 89), (90, 100)]
    scores = db.query(*(
        func.count(case(((Submission.score >= low) & (Submission.score < high + 1), 1))) for low, high in buckets
    )).join(latest, latest.c.id == Submission.id).filter(visible, Submission.status.in_(FINAL)).one()
    distribution = [
        {"range": f"{low}-{high}", "count": count}
        for (low, high), count in zip(buckets, scores)
    ]
    errors = [
        {"type": label, "count": counts[status]}
        for status, label in ERROR_LABELS if counts.get(status)
    ]
    errors.sort(key=lambda item: item["count"], reverse=True)

    rates = (
        db.query(Assignment.title, func.count(Submission.id), passed_count)
        .outerjoin(Submission, Submission.assignment_id == Assignment.id)
        .filter(scope).group_by(Assignment.id, Assignment.title, Assignment.created_at)
        .order_by(Assignment.created_at)
    )
    return {
        "pending_reviews": pending,
        "grading_errors": counts.get("error", 0),
        "pass_rate": passed_total / total if total else 0.0,
        "total_submissions": total,
        "today_submissions": trend[-1]["submitted"],
        "trend": trend,
        "score_distribution": distribution,
        "top_errors": errors[:5],
        "assignment_pass_rate": [
            {"title": title, "pass_rate": passed / count if count else 0.0}
            for title, count, passed in rates
        ],
    }
