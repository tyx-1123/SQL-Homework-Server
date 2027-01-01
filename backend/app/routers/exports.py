from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import class_scope, require_course_user, require_teacher
from ..models import ClassRoom, ExportJob, Project, ProjectPeriod, User
from ..schemas import ExportIn, ExportOut
from ..serializers import export_out
from ..services.project_queries import export_projects

router = APIRouter(prefix="/exports", tags=["exports"])

MEDIA_TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv; charset=utf-8",
    "zip": "application/zip",
}


def _download_url(job_id: str) -> str:
    return f"/api/v1/exports/{job_id}/download"


def _owned(db: Session, job_id: str, user: User) -> ExportJob:
    job = db.get(ExportJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="导出任务不存在")
    if job.requested_by != user.id:
        raise HTTPException(status_code=403, detail="无权访问该导出任务")
    if user.role == "student" and job.status == "done" and not job.reviewed_only:
        raise HTTPException(410, "旧版成绩单已失效，请重新导出")
    if job.content != "grades":
        require_teacher(user)
    return job


def _validate_project_files(db, user, payload, ids):
    require_teacher(user)
    if payload.format != "zip" or payload.scope == "assignment":
        raise HTTPException(422, "请选择大作业导出范围，文件格式为 ZIP")
    rows = export_projects(db, user, payload.scope, ids)
    if payload.scope == "class":
        allowed = db.query(ClassRoom.id).filter(ClassRoom.id.in_(ids), ClassRoom.teacher_id == user.id)
    elif payload.scope == "period":
        allowed = db.query(ProjectPeriod.id).filter(
            ProjectPeriod.id.in_(ids), class_scope(db, user, ProjectPeriod.class_id))
    elif payload.scope == "project":
        allowed = rows.with_entities(Project.id)
    else:
        allowed = None
    if allowed is not None and allowed.count() != len(ids):
        raise HTTPException(403, "选择范围包含无权访问或已更新的记录，请刷新后重选")
    if not rows.with_entities(Project.id).first():
        raise HTTPException(422, "所选范围暂无大作业提交")
    if payload.content == "reports" and not rows.with_entities(Project.id).filter(
            Project.status.in_(("passed", "needs_review"))).first():
        raise HTTPException(422, "最新提交尚无可下载的评分报告，可先导出学生原件")


@router.post("", response_model=ExportOut)
def create_export(
    payload: ExportIn,
    user: User = Depends(require_course_user),
    db: Session = Depends(get_db),
):
    if payload.scope != "term" and not payload.ids:
        raise HTTPException(status_code=422, detail="请选择导出对象")
    ids = list(dict.fromkeys(payload.ids)) if payload.scope != "term" else []
    if payload.content != "grades":
        _validate_project_files(db, user, payload, ids)
    elif payload.scope in ("project", "period"):
        raise HTTPException(422, "请选择要导出的大作业原件或评分报告")
    job = ExportJob(
        scope=payload.scope,
        content=payload.content,
        format=payload.format,
        ids_json=ids,
        requested_by=user.id,
        status="queued",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return export_out(job, _download_url(job.id))


@router.get("", response_model=list[ExportOut])
def list_exports(
    user: User = Depends(require_course_user),
    db: Session = Depends(get_db),
):
    query = db.query(ExportJob).filter_by(requested_by=user.id)
    if user.role == "student":
        query = query.filter((ExportJob.status != "done") | ExportJob.reviewed_only.is_(True))
    jobs = query.order_by(ExportJob.created_at.desc()).limit(50).all()
    return [export_out(job, _download_url(job.id)) for job in jobs]


@router.get("/{job_id}", response_model=ExportOut)
def get_export(
    job_id: str,
    user: User = Depends(require_course_user),
    db: Session = Depends(get_db),
):
    return export_out(_owned(db, job_id, user), _download_url(job_id))


@router.get("/{job_id}/download")
def download_export(
    job_id: str,
    user: User = Depends(require_course_user),
    db: Session = Depends(get_db),
):
    job = _owned(db, job_id, user)
    if job.status != "done" or not job.file_path:
        raise HTTPException(status_code=409, detail="导出文件尚未生成")
    path = Path(job.file_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="导出文件已丢失，请重新生成")
    prefix = "grades" if job.content == "grades" else "projects"
    return FileResponse(
        path,
        media_type=MEDIA_TYPES.get(job.format, "application/octet-stream"),
        filename=f"{prefix}-{job.id}.{job.format}",
        headers={"Cache-Control": "private, no-store"},
    )
