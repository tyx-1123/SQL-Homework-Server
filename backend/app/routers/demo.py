"""Local demo data to make the connected student flow inspectable."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Assignment, ClassRoom, User
from ..schemas import LoginOut
from ..security import create_token, hash_password
from ..serializers import user_out

router = APIRouter(prefix="/demo", tags=["demo"])


@router.post("/login", response_model=LoginOut)
def demo_login(db: Session = Depends(get_db)):
    from ..config import get_settings

    if not get_settings().demo_mode or get_settings().environment == "production":
        raise HTTPException(status_code=404, detail="演示模式未开启")
    room = db.query(ClassRoom).filter(ClassRoom.name == "演示班级").first()
    if room is None:
        room = ClassRoom(name="演示班级")
        db.add(room)
        db.flush()
    student = db.query(User).filter(User.account == "demo-student").first()
    if student is None:
        student = User(
            account="demo-student", name="演示学生", role="student",
            student_no="DEMO001", password_hash=hash_password("demo-only"), class_id=room.id,
        )
        db.add(student)
        db.flush()
    assignment = db.query(Assignment).filter(
        Assignment.title == "SQL 编辑器体验作业", Assignment.class_id == room.id
    ).first()
    if assignment is None:
        db.add(Assignment(
            title="SQL 编辑器体验作业",
            requirement="创建学生表，插入 Alice 和 Bob 两条记录，并按学号升序查询。",
            init_sql="-- 在此编写 SQL\nSELECT 1;\n",
            class_id=room.id,
            status="open",
        ))
    db.commit()
    db.refresh(student)
    return {"token": create_token(student.id, student.role), "user": user_out(student, db)}
