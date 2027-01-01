"""Small additive schema migrations for existing MySQL installations."""

from sqlalchemy import inspect, text

from .database import engine

LEASE = {"owner": "VARCHAR(36)", "heartbeat": "DATETIME", "attempts": "INT NOT NULL DEFAULT 0",
         "available_at": "DATETIME"}
COLUMNS = {
    "users": {"platform_admin": "BOOLEAN NOT NULL DEFAULT 0",
              "teacher_approved": "BOOLEAN NOT NULL DEFAULT 1"},
    "classes": {"teacher_id": "VARCHAR(36)"},
    "class_invites": {"expires_at": "DATETIME"},
    "attendance_sessions": {"code": "VARCHAR(8)"},
    "project_periods": {"rubric": "JSON"},
    "projects": {"class_id": "VARCHAR(36)", "period_id": "VARCHAR(36)", "review": "JSON"},
    "worker_status": {"project_capacity": "INT NOT NULL DEFAULT 1"},
    "assignments": {"expected_result": "JSON", "reference_sql": "TEXT",
                    "ignore_row_order": "BOOLEAN NOT NULL DEFAULT 0", "grading_config": "JSON"},
    "submissions": {"request_id": "VARCHAR(64)", "reviewed_at": "DATETIME"},
    "grading_tasks": {**LEASE, "snapshot": "JSON", "progress": "VARCHAR(80)"},
    "export_jobs": {**LEASE, "content": "VARCHAR(16) NOT NULL DEFAULT 'grades'",
                    "reviewed_only": "BOOLEAN NOT NULL DEFAULT 0"},
}


def migrate() -> None:
    with engine.begin() as conn:
        if not conn.scalar(text("SELECT GET_LOCK('sqlhw_additive_migration',30)")):
            raise RuntimeError("等待数据库迁移超时")
        try:
            if conn.scalar(text("SELECT 1 FROM users WHERE student_no IS NOT NULL GROUP BY student_no HAVING COUNT(*)>1 LIMIT 1")):
                raise RuntimeError("存在重复学号，请先核对并更正后重新启动。不会自动合并学生。")
            for table, definitions in COLUMNS.items():
                existing = {c["name"] for c in inspect(conn).get_columns(table)}
                changes = [f"ADD COLUMN {name} {ddl}" for name, ddl in definitions.items() if name not in existing]
                if changes:
                    conn.execute(text(f"ALTER TABLE {table} " + ", ".join(changes)))
            # Older installations stored regular teachers in the admin role.
            conn.execute(text("UPDATE users SET role='teacher' WHERE role='admin' AND platform_admin=0"))
            for table, column, nullability in [
                ("submissions", "sql_text", "NOT NULL"), ("assignments", "reference_sql", "NULL")
            ]:
                field = next(f for f in inspect(conn).get_columns(table) if f["name"] == column)
                if type(field["type"]).__name__ == "TEXT":
                    conn.execute(text(f"ALTER TABLE {table} MODIFY COLUMN {column} MEDIUMTEXT {nullability}"))
            submitted = next(f for f in inspect(conn).get_columns("submissions") if f["name"] == "submitted_at")
            if submitted["type"].fsp != 6:
                conn.execute(text("ALTER TABLE submissions MODIFY COLUMN submitted_at DATETIME(6) NOT NULL"))
            for table, name, fields, unique in [
                ("users", "uq_student_no", "student_no", "UNIQUE"),
                ("classes", "ix_classes_teacher_id", "teacher_id", ""),
                ("projects", "ix_project_scope", "period_id,student_id,created_at,id", ""),
                ("projects", "ix_project_queue", "status,available_at,created_at", ""),
                ("submissions", "uq_student_request", "student_id,request_id", "UNIQUE"),
                ("submissions", "ix_submitted_student", "student_id,submitted_at", ""),
                ("submissions", "ix_assignment_student_time", "assignment_id,student_id,submitted_at,id", ""),
                ("grading_tasks", "ix_grade_queue", "status,available_at,created_at", ""),
                ("export_jobs", "ix_export_queue", "status,available_at,created_at", ""),
            ]:
                if not any(idx["name"] == name for idx in inspect(conn).get_indexes(table)):
                    conn.execute(text(f"CREATE {unique} INDEX {name} ON {table} ({fields})"))
        finally:
            conn.execute(text("SELECT RELEASE_LOCK('sqlhw_additive_migration')"))
