from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user
from ..models import Assignment, SandboxSession, SystemSetting, User
from ..schemas import CamelModel, ExecuteOut, SandboxExecuteIn, SandboxSessionOut
from ..services import sandbox, student_context

router = APIRouter(prefix="/sandbox", tags=["sandbox"])


class SessionIn(CamelModel):
    assignment_id: str


def _owned_session(db: Session, session_id: str, user: User) -> SandboxSession:
    session = db.get(SandboxSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="沙箱会话不存在")
    if session.student_id != user.id:
        raise HTTPException(status_code=403, detail="无权使用该沙箱会话")
    return session


@router.post("/sessions", response_model=SandboxSessionOut)
def create_session(
    payload: SessionIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.role != "student":
        raise HTTPException(status_code=403, detail="只有学生可以创建沙箱")
    assignment = db.get(Assignment, payload.assignment_id)
    if assignment is None:
        raise HTTPException(status_code=404, detail="作业不存在")
    if assignment.class_id != user.class_id:
        raise HTTPException(status_code=403, detail="无权使用该作业的沙箱")

    try:
        context = student_context.build(user.id, user.student_no)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    try:
        data = sandbox.create_session(context)
    except sandbox.SandboxError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    session = SandboxSession(
        assignment_id=assignment.id,
        student_id=user.id,
        database_name=data["database"],
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return {"session_id": session.id, "database": session.database_name, "schema": data.get("schema", [])}


@router.post("/sessions/{session_id}/execute", response_model=ExecuteOut)
def execute_sql(
    session_id: str,
    payload: SandboxExecuteIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _owned_session(db, session_id, user)
    try:
        context = student_context.build(user.id, user.student_no)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    try:
        settings = db.get(SystemSetting, 1) or SystemSetting()
        data = sandbox.execute(context, payload.sql, settings.sandbox_timeout_ms or 5000,
                               settings.sandbox_row_limit or 100)
    except sandbox.SandboxError as exc:
        return {"ok": False, "message": str(exc)}
    return {
        "ok": bool(data.get("ok")),
        "message": data.get("message"),
        "result": data.get("result"),
        "schema": data.get("schema"),
        "error_line": data.get("error_line"),
    }


@router.post("/sessions/{session_id}/explain", response_model=ExecuteOut)
def explain_sql(
    session_id: str,
    payload: SandboxExecuteIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _owned_session(db, session_id, user)
    try:
        context = student_context.build(user.id, user.student_no)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    try:
        data = sandbox.explain(context, payload.sql)
    except sandbox.SandboxError as exc:
        return {"ok": False, "message": str(exc)}
    return {"ok": bool(data.get("ok")), "message": data.get("message"), "explain": data.get("explain")}
