import uuid
from datetime import datetime

from sqlalchemy import JSON, UniqueConstraint, Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text, func

from sqlalchemy.dialects.mysql import DATETIME, MEDIUMBLOB, MEDIUMTEXT
from sqlalchemy.orm import deferred

from .database import Base


def new_id() -> str:
    return uuid.uuid4().hex


class User(Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("student_no", name="uq_student_no"),)

    id = Column(String(36), primary_key=True, default=new_id)
    account = Column(String(64), unique=True, nullable=False, index=True)
    name = Column(String(64), nullable=False)
    role = Column(String(16), nullable=False, default="student")  # student | teacher | admin
    platform_admin = Column(Boolean, nullable=False, default=False)
    teacher_approved = Column(Boolean, nullable=False, default=True)
    student_no = Column(String(32), nullable=True)
    password_hash = Column(String(255), nullable=False)
    class_id = Column(String(36), ForeignKey("classes.id"), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.now, nullable=False)


class ClassRoom(Base):
    __tablename__ = "classes"

    id = Column(String(36), primary_key=True, default=new_id)
    name = Column(String(80), unique=True, nullable=False)
    teacher_id = Column(String(36), index=True)
    created_at = Column(DateTime, default=datetime.now, nullable=False)


class ClassInvite(Base):
    __tablename__ = "class_invites"

    code = Column(String(8), primary_key=True)
    expires_at = Column(DateTime)
    # A retired code keeps its unique key, but can no longer resolve to a class.
    class_id = Column(String(36), ForeignKey("classes.id"), unique=True, nullable=True)


class AttendanceSession(Base):
    __tablename__ = "attendance_sessions"

    code = Column(String(8))  # Null for sessions created before attendance codes.
    id = Column(String(36), primary_key=True, default=new_id)
    class_id = Column(String(36), ForeignKey("classes.id"), nullable=False, index=True)
    title = Column(String(100), nullable=False)
    started_at = Column(DateTime, nullable=False)
    ends_at = Column(DateTime, nullable=False)


class AttendanceEntry(Base):
    __tablename__ = "attendance_entries"

    # Preserve the roster as it was when the teacher started the session.
    session_id = Column(String(36), ForeignKey("attendance_sessions.id"), primary_key=True)
    student_id = Column(String(36), primary_key=True, index=True)
    student_no = Column(String(32))
    name = Column(String(64), nullable=False)
    signed_at = Column(DateTime)


class TeachingResource(Base):
    __tablename__ = "teaching_resources"

    id = Column(String(36), primary_key=True, default=new_id)
    class_id = Column(String(36), ForeignKey("classes.id"), nullable=False, index=True)
    filename = Column(String(200), nullable=False)
    description = Column(String(500), nullable=False, default="")
    size = Column(Integer, nullable=False)
    content = deferred(Column(MEDIUMBLOB, nullable=False))
    created_at = Column(DateTime, nullable=False, default=datetime.now)


class Assignment(Base):
    __tablename__ = "assignments"

    id = Column(String(36), primary_key=True, default=new_id)
    title = Column(String(200), nullable=False)
    requirement = Column(Text, nullable=False, default="")
    reference_image = Column(String(500), nullable=True)
    expected_result = Column(JSON, nullable=True)
    reference_sql = Column(MEDIUMTEXT, nullable=True)
    grading_config = Column(JSON, nullable=True)
    ignore_row_order = Column(Boolean, nullable=False, default=False)
    init_sql = Column(Text, nullable=True)
    class_id = Column(String(36), ForeignKey("classes.id"), nullable=False, index=True)
    deadline = Column(String(32), nullable=True)
    status = Column(String(16), nullable=False, default="open")  # open | closed
    created_by = Column(String(36), ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.now, nullable=False)


class Submission(Base):
    __tablename__ = "submissions"
    __table_args__ = (UniqueConstraint("student_id", "request_id", name="uq_student_request"),)

    id = Column(String(36), primary_key=True, default=new_id)
    assignment_id = Column(String(36), ForeignKey("assignments.id"), nullable=False, index=True)
    student_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    sql_text = Column(MEDIUMTEXT, nullable=False)
    file_name = Column(String(255), nullable=True)
    submitted_at = Column(DATETIME(fsp=6), default=func.now(6), nullable=False, index=True)
    status = Column(String(32), nullable=False, default="queued")
    score = Column(Float, nullable=True)
    teacher_comment = Column(Text, nullable=True)
    ai_raw = Column(JSON, nullable=True)
    request_id = Column(String(64), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)


class Lease:
    owner = Column(String(36), nullable=True)
    heartbeat = Column(DateTime, nullable=True)
    attempts = Column(Integer, default=0, nullable=False)
    available_at = Column(DateTime, nullable=True)


class ProjectPeriod(Base):
    __tablename__ = "project_periods"
    __table_args__ = (UniqueConstraint("class_id", "name", name="uq_period_name"),)
    id = Column(String(36), primary_key=True, default=new_id)
    class_id = Column(String(36), ForeignKey("classes.id"), nullable=False)
    name = Column(String(100), nullable=False)
    start = Column(DateTime, nullable=False)
    deadline = Column(DateTime, nullable=False)
    format = Column(String(16), nullable=False)
    attempts = Column(Integer, nullable=False)
    template = deferred(Column(MEDIUMBLOB))
    rubric = Column(JSON, nullable=True)
    extensions = Column(JSON, nullable=False, default=dict)


class Project(Lease, Base):
    """一份自拟大作业也是一个可恢复的后台任务，原件不通过静态目录提供。"""
    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("student_id", "request_id", name="uq_project_request"),)

    id = Column(String(36), primary_key=True, default=new_id)
    student_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    class_id = Column(String(36))
    period_id = Column(String(36))
    review = Column(JSON)
    request_id = Column(String(64), nullable=False)
    fingerprint = Column(String(64), nullable=False)
    title = Column(String(160), nullable=False)
    document = deferred(Column(MEDIUMBLOB, nullable=False))
    setup_sql = deferred(Column(MEDIUMTEXT, nullable=False))
    snapshot = Column(JSON, nullable=False)
    report = deferred(Column(JSON))
    score = Column(Float)
    status = Column(String(16), default="queued", nullable=False, index=True)
    progress = Column(String(180), nullable=True)
    created_at = Column(DATETIME(fsp=6), default=func.now(6), nullable=False, index=True)


class GradingTask(Lease, Base):
    __tablename__ = "grading_tasks"

    id = Column(String(36), primary_key=True, default=new_id)
    submission_id = Column(String(36), ForeignKey("submissions.id"), nullable=False, index=True)
    status = Column(String(16), nullable=False, default="queued")
    error = Column(Text, nullable=True)
    snapshot = Column(JSON, nullable=True)
    progress = Column(String(80), nullable=True)
    created_at = Column(DateTime, default=datetime.now, nullable=False)
    finished_at = Column(DateTime, nullable=True)


class GradingStage(Base):
    __tablename__ = "grading_stages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(String(36), ForeignKey("grading_tasks.id"), nullable=False, index=True)
    stage = Column(String(32), nullable=False)
    ok = Column(Boolean, nullable=False)
    report = Column(Text, nullable=False, default="")
    sort_order = Column(Integer, nullable=False, default=0)


class SandboxSession(Base):
    __tablename__ = "sandbox_sessions"

    id = Column(String(36), primary_key=True, default=new_id)
    assignment_id = Column(String(36), ForeignKey("assignments.id"), nullable=False, index=True)
    student_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    database_name = Column(String(80), nullable=False)
    created_at = Column(DateTime, default=datetime.now, nullable=False)


class ExportJob(Lease, Base):
    __tablename__ = "export_jobs"

    id = Column(String(36), primary_key=True, default=new_id)
    scope = Column(String(16), nullable=False)
    content = Column(String(16), nullable=False, default="grades")
    reviewed_only = Column(Boolean, nullable=False, default=False)
    format = Column(String(8), nullable=False)
    ids_json = Column(JSON, nullable=False, default=list)
    status = Column(String(16), nullable=False, default="queued")
    progress = Column(Integer, nullable=False, default=0)
    file_path = Column(String(500), nullable=True)
    requested_by = Column(String(36), ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.now, nullable=False)


class WorkerStatus(Base):
    __tablename__ = "worker_status"
    id = Column(String(36), primary_key=True)
    heartbeat = Column(DateTime, nullable=False)
    capacity = Column(Integer, nullable=False)
    project_capacity = Column(Integer, nullable=False, default=1)


class ModelUsage(Base):
    __tablename__ = "model_usage"
    day = Column(String(10), primary_key=True)
    calls = Column(Integer, nullable=False, default=0)
    cost = Column(Float, nullable=False, default=0)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    actor = Column(String(36), nullable=False)
    action = Column(String(64), nullable=False)
    target = Column(String(36), nullable=False)
    details = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.now, nullable=False)


class SystemSetting(Base):
    __tablename__ = "system_settings"

    id = Column(Integer, primary_key=True, default=1)
    pass_score = Column(Integer, nullable=False, default=60)
    max_submissions_per_day = Column(Integer, nullable=False, default=5)
    sandbox_timeout_ms = Column(Integer, nullable=False, default=5000)
    sandbox_row_limit = Column(Integer, nullable=False, default=100)
    model_name = Column(String(80), nullable=False, default="")
