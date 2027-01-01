"""Class attendance, using server time and the roster at publication."""
import csv
import secrets
from datetime import datetime, timedelta
from io import StringIO

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import class_scope, require_course_user, require_room, require_teacher
from ..models import AttendanceEntry, AttendanceSession, AuditEvent, ClassRoom, User
from ..schemas import CamelModel
from ..services import login_guard

router = APIRouter(prefix="/attendance", tags=["attendance"])


class AttendanceCode(CamelModel):
    code: str = Field(pattern=r"^[0-9]{4,8}$")


class StartAttendance(AttendanceCode):
    class_id: str
    title: str = Field(min_length=1, max_length=100)
    minutes: int = Field(ge=1, le=180)


def _stamp(value):
    return value.isoformat(timespec="seconds") if value else None


def _session(db, key, user, *, lock=False):
    event = db.get(AttendanceSession, key, with_for_update=lock)
    if not event:
        raise HTTPException(404, "签到不存在")
    if user.role == "teacher":
        require_room(db, user, event.class_id)
    elif event.class_id != user.class_id:
        raise HTTPException(403, "无权参加该班级的签到")
    return event


@router.post("", status_code=201)
def start(body: StartAttendance, teacher: User = Depends(require_teacher), db: Session = Depends(get_db)):
    require_room(db, teacher, body.class_id)
    title = body.title.strip()
    if not title:
        raise HTTPException(422, "请填写签到主题")
    students = db.query(User.id, User.student_no, User.name).filter_by(class_id=body.class_id, role="student").all()
    if not students:
        raise HTTPException(422, "该班级暂无学生，暂时无法发起签到")
    now = datetime.now().replace(microsecond=0)
    event = AttendanceSession(class_id=body.class_id, title=title, code=body.code, started_at=now,
                              ends_at=now + timedelta(minutes=body.minutes))
    db.add(event)
    db.flush()
    db.add_all([AttendanceEntry(session_id=event.id, student_id=s.id, student_no=s.student_no, name=s.name)
                for s in students])
    db.add(AuditEvent(actor=teacher.id, action="start_attendance", target=event.id))
    db.commit()
    return {"id": event.id}


@router.get("")
def listing(user: User = Depends(require_course_user), db: Session = Depends(get_db)):
    teacher = user.role == "teacher"
    query = (db.query(AttendanceSession, ClassRoom.name)
             .join(ClassRoom, AttendanceSession.class_id == ClassRoom.id)
             .join(AttendanceEntry, AttendanceSession.id == AttendanceEntry.session_id))
    if teacher:
        query = (query.filter(class_scope(db, user, AttendanceSession.class_id))
                 .add_columns(func.count(), func.count(AttendanceEntry.signed_at))
                 .group_by(AttendanceSession.id, ClassRoom.name))
    else:
        query = query.filter(AttendanceSession.class_id == user.class_id,
                             AttendanceEntry.student_id == user.id).add_columns(AttendanceEntry.signed_at)
    rows = query.order_by(AttendanceSession.started_at.desc(), AttendanceSession.id.desc()).all()
    now = datetime.now()
    result = []
    for event, room, *values in rows:
        data = dict(id=event.id, title=event.title, classId=event.class_id, className=room,
                    startedAt=_stamp(event.started_at), endsAt=_stamp(event.ends_at), active=bool(event.code) and event.ends_at > now)
        if teacher:
            data.update(total=values[0], signed=values[1])
            if data["active"]:
                data["code"] = event.code
        else:
            data.update(signedAt=_stamp(values[0]))
        result.append(data)
    return result


@router.post("/{key}/sign")
def sign(key: str, body: AttendanceCode, user: User = Depends(require_course_user),
         db: Session = Depends(get_db)):
    if user.role != "student":
        raise HTTPException(403, "仅学生可以签到")
    # Signing and early closure serialize on the same session row.
    event = _session(db, key, user, lock=True)
    entry = db.get(AttendanceEntry, (event.id, user.id))
    if not entry:
        raise HTTPException(403, "不在本次签到名单中")
    now = datetime.now().replace(microsecond=0)
    if not event.code or now >= event.ends_at:
        raise HTTPException(409, "签到已结束")
    attempt = f"attendance:{event.id}:{user.id}"
    if login_guard.blocked(attempt, window_seconds=30):
        raise HTTPException(429, "签到码尝试次数过多，请 30 秒后再试")
    if not secrets.compare_digest(event.code, body.code):
        login_guard.failed(attempt)
        raise HTTPException(422, "签到码错误，请向老师确认后重试")
    login_guard.succeeded(attempt)
    if entry.signed_at is None:
        entry.signed_at = now
        db.commit()
    return {"signedAt": _stamp(entry.signed_at)}


@router.post("/{key}/close", status_code=204)
def close(key: str, teacher: User = Depends(require_teacher), db: Session = Depends(get_db)):
    event = _session(db, key, teacher, lock=True)
    now = datetime.now().replace(microsecond=0)
    if event.ends_at > now:
        event.ends_at = now
        db.add(AuditEvent(actor=teacher.id, action="close_attendance", target=event.id))
        db.commit()
    return Response(status_code=204)


def _entries(db, event):
    return db.query(AttendanceEntry).filter_by(session_id=event.id).order_by(
        AttendanceEntry.student_no, AttendanceEntry.name, AttendanceEntry.student_id)


@router.get("/{key}/roster")
def roster(key: str, teacher: User = Depends(require_teacher), db: Session = Depends(get_db)):
    event = _session(db, key, teacher)
    return [dict(id=e.student_id, studentNo=e.student_no, name=e.name, signedAt=_stamp(e.signed_at))
            for e in _entries(db, event)]


@router.get("/{key}/roster.csv")
def export_roster(key: str, teacher: User = Depends(require_teacher), db: Session = Depends(get_db)):
    event = _session(db, key, teacher)
    room = db.get(ClassRoom, event.class_id)
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["班级", "签到主题", "开始时间", "截止时间", "学号", "姓名", "签到状态", "签到时间"])
    for entry in _entries(db, event):
        row = [room.name, event.title, _stamp(event.started_at), _stamp(event.ends_at),
               entry.student_no or "", entry.name, "已签到" if entry.signed_at else "未签到",
               _stamp(entry.signed_at) or ""]
        writer.writerow(["'" + v if v.lstrip().startswith(("=", "+", "-", "@")) else v for v in row])
    return Response(output.getvalue().encode("utf-8-sig"), media_type="text/csv", headers={
        "Content-Disposition": 'attachment; filename="attendance.csv"', "Cache-Control": "private, no-store"})
