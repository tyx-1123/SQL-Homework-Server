from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user
from ..models import Assignment, User
from ..services.docx_import import extract_docx

router = APIRouter(prefix="/imports", tags=["imports"])


@router.post("/assignments/{assignment_id}/docx")
async def import_docx(
    assignment_id: str,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.role != "student":
        raise HTTPException(status_code=403, detail="只有学生可以导入作业")
    assignment = db.get(Assignment, assignment_id)
    if assignment is None:
        raise HTTPException(status_code=404, detail="作业不存在")
    if assignment.class_id != user.class_id:
        raise HTTPException(status_code=403, detail="无权访问该作业")
    if not (file.filename or "").lower().endswith(".docx"):
        raise HTTPException(status_code=422, detail="请选择 .docx Word 文件")
    content = await file.read(15 * 1024 * 1024 + 1)
    if not content:
        raise HTTPException(status_code=422, detail="Word 文件为空")
    if len(content) > 15 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Word 文件不能超过 15 MB")
    try:
        return extract_docx(content)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
