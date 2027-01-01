"""Student-authored reports, separate from teacher-authored assignments."""
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy import func
from sqlalchemy.orm import Session, undefer

from ..config import get_settings
from ..database import get_db
from ..deps import class_scope, require_course_user, require_teacher, require_room
from ..models import ClassRoom, Project, ProjectPeriod, User
from ..schemas import Weights
from ..services import langgraph_flow, project_rubric, project_checks
from ..services.project_document import MAX_DOCUMENT, missing_initial_table, parse_project
from ..services.project_review import ReviewIn, effective_report, publish
from ..services.project_queries import ORDER, MAX_SUBMISSIONS, ranked_projects, summary
from ..services.project_report import teacher_docx
from ..services.submission_queries import check_daily_limit

router = APIRouter(prefix="/projects", tags=["projects"])
ACTIVE = ("queued", "running")


def student_only(user: User = Depends(require_course_user)):
    if user.role != "student":
        raise HTTPException(403, "只有学生可以提交大作业")
    return user


def read_report(file: UploadFile):
    name = Path(file.filename or "").name
    if not name.lower().endswith(".docx"):
        raise HTTPException(422, "请上传 .docx 格式的综合实践报告")
    content = file.file.read(MAX_DOCUMENT + 1)
    try:
        return content, parse_project(content, name)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/preview")
def preview(file: UploadFile = File(...), period_id: str | None = Form(None, alias="periodId"),
            user: User = Depends(student_only), db: Session = Depends(get_db)):
    period = db.get(ProjectPeriod, period_id) if period_id else None
    if period_id and (not period or period.class_id != user.class_id or period.format != "practice"):
        raise HTTPException(403, "请选择本班发布的大作业")
    data = {k: v for k, v in read_report(file)[1].items() if not k.startswith("_")}
    data["maxScore"] = project_rubric.maximum(period.rubric if period else None)
    for question in data["questions"]:
        if not question.get("documentOnly") and project_checks.transaction_gap(question["sql"], question["requirement"]):
            data["warnings"].append(f"{question['title']} 要求整体回滚，当前只识别到提交路径，请补充异常处理。")
    return data


@router.post("")
def submit(file: UploadFile = File(...), setup: str | None = Form(None), title: str = Form(..., max_length=160),
           period_id: str | None = Form(None, alias="periodId", max_length=36),
           request_id: str = Form(..., alias="requestId", min_length=8, max_length=64),
           user: User = Depends(student_only), db: Session = Depends(get_db)):
    content, parsed = read_report(file)
    setup, title = (setup if setup is not None else parsed["setupSql"]).strip(), title.strip()
    if not title:
        raise HTTPException(422, "请填写大作业名称")
    scripts = [q["sql"] for q in parsed["questions"]]
    if len(json.dumps([setup, *scripts], ensure_ascii=True)) > 940000 or len(setup.encode()) > 500000:
        raise HTTPException(413, "SQL 总量超出执行器限制，请精简初始化数据")
    if not setup and (table := missing_initial_table([q["sql"] for q in parsed["questions"] if not q.get("documentOnly")])):
        raise HTTPException(422, f"本次从空库开始，引用表 {table} 前未建表。请在预览页补充建表和初始数据，未计入提交次数。")
    parts = [title, setup, period_id] if period_id else [title, setup]
    fingerprint = hashlib.sha256(content + json.dumps(parts).encode()).hexdigest()
    user = db.query(User).filter_by(id=user.id).populate_existing().with_for_update().one()
    mine = db.query(Project).filter_by(student_id=user.id)
    previous = mine.filter_by(request_id=request_id).one_or_none()
    if previous:
        if previous.fingerprint != fingerprint:
            raise HTTPException(409, "请求标识已用于其他内容")
        return {"id": previous.id}
    if not period_id:
        raise HTTPException(422, "请先加入班级并选择教师发布的大作业")
    period = db.get(ProjectPeriod, period_id)
    if not period or period.class_id != user.class_id:
        raise HTTPException(403, "请选择本班发布的大作业")
    if period.format != "practice":
        raise HTTPException(422, "此批次不再接受提交，请选择综合实践报告批次")
    deadline = datetime.fromisoformat(period.extensions.get(user.id, period.deadline.isoformat()))
    if not period.start <= datetime.now() <= deadline:
        raise HTTPException(409, "当前不在提交时间内")
    limit = period.attempts
    mine = mine.filter_by(period_id=period_id, class_id=user.class_id)
    count, last, now = mine.with_entities(func.count(Project.id), func.max(Project.created_at), func.now(6)).one()
    if count >= limit:
        raise HTTPException(409, f"大作业累计最多提交 {limit} 次，已用完提交次数。")
    if mine.filter(Project.status.in_(ACTIVE)).first():
        raise HTTPException(409, "上一份大作业仍在判研，请完成后重交")
    if not langgraph_flow.is_configured():
        raise HTTPException(503, "判研服务未配置，本次未计入提交次数")
    settings = check_daily_limit(db, user.id)
    config = get_settings()
    job = Project(student_id=user.id, period_id=period_id, class_id=user.class_id,
                  request_id=request_id, fingerprint=fingerprint, document=content,
                  setup_sql=setup, title=title, progress="等待判研",
                  created_at=last + timedelta(microseconds=1) if last and last >= now else now,
                  snapshot={"diagnosticVersion": 2, "limit": limit, "periodName": period.name,
                            "count": len(scripts), "weights": Weights().model_dump(),
                            **project_rubric.snapshot(period.rubric),
                            "chapters": parsed["chapters"],
                            "models": [config.llm_model, config.llm_vision_model],
                            "pass": max(60, settings.pass_score if settings else 60),
                            "timeout": settings.sandbox_timeout_ms if settings else 5000})
    db.add(job)
    db.commit()
    return {"id": job.id}


def project_group(db, job):
    return db.query(Project).filter_by(student_id=job.student_id, period_id=job.period_id, class_id=job.class_id)


@router.get("")
def listing(user: User = Depends(require_course_user), db: Session = Depends(get_db)):
    student = user.role == "student"
    scope = Project.student_id == user.id if student else class_scope(db, user, Project.class_id)
    ranked = ranked_projects(db, scope)
    rows = (db.query(Project, User, ClassRoom.name, ranked.c.total, ranked.c.pos).select_from(Project)
            .join(ranked, Project.id == ranked.c.id)
            .join(User, User.id == Project.student_id).outerjoin(ClassRoom, ClassRoom.id == Project.class_id)
            .filter(True if student else ranked.c.pos == 1).order_by(*ORDER))
    return [summary(job, u, room, n - pos + 1, teacher=not student) for job, u, room, n, pos in rows]


def require_latest(db: Session, job: Project, user: User):
    if user.role == "teacher":
        require_room(db, user, job.class_id)
    elif job.student_id != user.id:
        raise HTTPException(404, "大作业不存在")
    latest = project_group(db, job).with_entities(Project.id).order_by(*ORDER).first()
    if not latest or latest.id != job.id:
        raise HTTPException(409, "学生已重交，请刷新查看最新提交")


def word_download(content, filename):
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}.docx"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{project_id}/download")
def download_original(project_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    job = db.get(Project, project_id)
    if not job:
        raise HTTPException(404, "大作业不存在")
    require_latest(db, job, user)
    return word_download(job.document, f"project-{job.id}")


@router.get("/{project_id}/report.docx")
def download_report(project_id: str, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    job = db.get(Project, project_id)
    if not job:
        raise HTTPException(404, "大作业不存在")
    require_latest(db, job, user)
    if job.status not in ("passed", "needs_review"):
        raise HTTPException(409, "最终报告尚未生成")
    student = db.get(User, job.student_id)
    room = db.get(ClassRoom, job.class_id) if job.class_id else None
    count = project_group(db, job).count()
    row = summary(job, student, room.name if room else None, count, teacher=True)
    return word_download(teacher_docx(row, effective_report(job, student.student_no)), f"grading-{job.id}")


@router.get("/{project_id}")
def report(project_id: str, user: User = Depends(require_course_user), db: Session = Depends(get_db)):
    job = db.query(Project).options(undefer(Project.report)).filter_by(id=project_id).one_or_none()
    if not job or (user.role == "student" and job.student_id != user.id):
        raise HTTPException(404, "报告不存在")
    if user.role == "teacher":
        require_latest(db, job, user)
    if job.status not in ("passed", "needs_review"):
        raise HTTPException(409, "最终报告尚未生成")
    if user.role == "student" and not job.review:
        raise HTTPException(403, "教师复核发布后可查看成绩和评分报告")
    student = db.get(User, job.student_id)
    data = effective_report(job, student.student_no)
    questions = [{key: q.get(key) for key in ("title", "score", "weight", "status", "stages", "notes", "difficulty", "verification")}
                 for q in data["questions"]]
    return {"review": job.review, "diagnosticVersion": data.get("diagnosticVersion", 1), "score": data["score"], "pending": data["pending"], "questions": questions,
            "maxScore": data.get("maxScore", 100), "rubricVersion": data.get("rubricVersion"),
            "rubric": job.snapshot.get("rubric"),
            "chapters": [{k: ch[k] for k in ("title", "score", "weight", "items", "review")}
                         for ch in data.get("chapters", [])],
            "baseScore": data.get("baseScore", data["score"]), "difficultyBonus": data.get("difficultyBonus"),
            "prefix": data["prefix"] if user.role == "student" else None}


def lock_latest(db, project_id, user):
    student_id = db.query(Project.student_id).filter_by(id=project_id).scalar()
    if not student_id or (user.role == "student" and student_id != user.id):
        raise HTTPException(404, "大作业不存在")
    db.query(User.id).filter_by(id=student_id).with_for_update().one()
    job = db.get(Project, project_id, with_for_update=True)
    require_latest(db, job, user)
    return job


@router.post("/{project_id}/review")
def review(project_id: str, payload: ReviewIn, user: User = Depends(require_teacher), db: Session = Depends(get_db)):
    return publish(db, lock_latest(db, project_id, user), user, payload)


@router.post("/{project_id}/retry")
def retry(project_id: str, user: User = Depends(require_course_user), db: Session = Depends(get_db)):
    latest = lock_latest(db, project_id, user)
    if latest.status != "error":
        raise HTTPException(409, "只能重试最近一份判研异常的大作业")
    if latest.attempts >= get_settings().grading_max_attempts:
        raise HTTPException(409, "重试次数已达上限，请联系教师检查判研服务")
    latest.available_at = None
    latest.status, latest.progress = "queued", "等待继续判研"
    db.commit()
    return {"id": latest.id}
