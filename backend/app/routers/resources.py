"""Private class files. Only metadata is loaded for the resource index."""
import re
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import class_scope, require_course_user, require_room, require_teacher
from ..models import AuditEvent, ClassRoom, TeachingResource, User
from ..serializers import fmt

router = APIRouter(prefix="/resources", tags=["resources"])
MAX_BYTES = 15 * 1024 * 1024
EXTENSIONS = {".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".pdf", ".txt", ".md", ".sql", ".csv",
              ".png", ".jpg", ".jpeg", ".webp", ".zip", ".rar", ".7z"}


def _metadata(item, room):
    return dict(id=item.id, classId=item.class_id, className=room, filename=item.filename,
                description=item.description, size=item.size, createdAt=fmt(item.created_at))


@router.get("")
def listing(user: User = Depends(require_course_user), db: Session = Depends(get_db)):
    scope = (class_scope(db, user, TeachingResource.class_id) if user.role == "teacher"
             else TeachingResource.class_id == user.class_id)
    rows = (db.query(TeachingResource, ClassRoom.name).join(ClassRoom, ClassRoom.id == TeachingResource.class_id)
            .filter(scope).order_by(TeachingResource.created_at.desc(), TeachingResource.id.desc()))
    return [_metadata(item, room) for item, room in rows]


@router.post("", status_code=201)
def upload(class_id: str = Form(..., alias="classId"), description: str = Form("", max_length=500),
           file: UploadFile = File(...), teacher: User = Depends(require_teacher), db: Session = Depends(get_db)):
    require_room(db, teacher, class_id)
    name = (file.filename or "").strip()
    if not name or len(name) > 200 or re.search(r'[\x00-\x1f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]', name):
        raise HTTPException(422, "文件名含特殊字符或超过 200 字，请重命名后上传")
    if Path(name).suffix.lower() not in EXTENSIONS:
        raise HTTPException(422, "请选择文档、课件、表格、图片、SQL 脚本或压缩包")
    content = file.file.read(MAX_BYTES + 1)
    if not content:
        raise HTTPException(422, "不能上传空文件")
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "单个教学资源不能超过 15 MB")
    item = TeachingResource(class_id=class_id, filename=name, description=description.strip(),
                            size=len(content), content=content)
    db.add(item)
    db.flush()
    db.add(AuditEvent(actor=teacher.id, action="upload_resource", target=item.id,
                      details={"classId": class_id, "filename": name}))
    db.commit()
    return _metadata(item, db.get(ClassRoom, class_id).name)


@router.get("/{key}/download")
def download(key: str, user: User = Depends(require_course_user), db: Session = Depends(get_db)):
    item = db.get(TeachingResource, key)
    if item is None:
        raise HTTPException(404, "教学资源不存在或已移除")
    if user.role == "teacher":
        require_room(db, user, item.class_id)
    elif item.class_id != user.class_id:
        raise HTTPException(403, "无权下载其他班级的资源")
    return Response(item.content, media_type="application/octet-stream", headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(item.filename, safe=""),
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


@router.delete("/{key}", status_code=204)
def remove(key: str, teacher: User = Depends(require_teacher), db: Session = Depends(get_db)):
    item = db.get(TeachingResource, key, with_for_update=True)
    if item is None:
        raise HTTPException(404, "教学资源不存在或已移除")
    require_room(db, teacher, item.class_id)
    db.add(AuditEvent(actor=teacher.id, action="delete_resource", target=item.id,
                      details={"classId": item.class_id, "filename": item.filename}))
    db.delete(item)
    db.commit()
    return Response(status_code=204)
