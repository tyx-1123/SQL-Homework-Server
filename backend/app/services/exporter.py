import csv
import io
import logging
import re
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook
from sqlalchemy.orm import defer

from ..deps import class_scope
from ..config import get_settings
from ..database import SessionLocal
from ..models import Assignment, ClassRoom, ExportJob, Project, ProjectPeriod, Submission, User
from ..serializers import fmt, stage_out
from .project_queries import export_projects, ranked_projects, summary
from .project_report import teacher_docx
from .project_review import effective_report
from .project_rubric import maximum as rubric_maximum
from .submission_queries import FINAL, latest_stages, latest_submissions, published, student_status, submission_rows


def _collect(db, job: ExportJob, requester: User) -> list[dict]:
    query = submission_rows(db).options(defer(Submission.sql_text), defer(Submission.ai_raw))
    if job.scope == "assignment":
        query = query.filter(Submission.assignment_id.in_(job.ids_json or []))
    elif job.scope == "class":
        query = query.filter(Assignment.class_id.in_(job.ids_json or []))
    if requester.role == "teacher":
        ids = (job.ids_json or []) if job.scope == "assignment" else None
        query = query.filter(class_scope(db, requester, Assignment.class_id))
        latest = latest_submissions(db, assignment_ids=ids, include_grade=True)
        query = query.join(latest, latest.c.id == Submission.id).add_columns(
            latest.c.submission_count, latest.c.final_score)
    else:
        query = query.filter(Submission.student_id == requester.id, Assignment.class_id == requester.class_id)

    rows = query.order_by(Submission.submitted_at, Submission.id).all()
    student_view = requester.role == "student"
    visible = {s.id for s, *_ in rows if not student_view or published(s)}
    stages = latest_stages(db, list(visible))
    return [
        {
            "key": (student.id, assignment.id),
            "class_id": assignment.class_id,
            "student_view": student_view,
            "submission_count": totals[0] if totals else None,
            "final_score": totals[1] if totals else None,
            "student_no": student.student_no or "",
            "student_name": student.name,
            "class_name": room,
            "assignment": assignment.title,
            "submitted_at": fmt(submission.submitted_at),
            "status": student_status(submission) if student_view else submission.status,
            "score": submission.score if submission.id in visible and submission.score is not None else "",
            "comment": (submission.teacher_comment or "") if submission.id in visible else "",
            "stages": stages.get(submission.id, []),
        }
        for submission, assignment, student, room, *totals in rows
    ]


SUMMARY_HEADER = ["学号", "姓名", "班级", "作业", "提交时间", "状态", "得分", "教师批注", "判研阶段摘要"]
DETAIL_HEADER = ["学号", "姓名", "作业", "阶段", "结论", "报告"]
GRADE_HEADER = ["学号", "姓名", "班级", "作业", "提交次数", "最后一次确认分"]


def _grades(rows, student_view):
    if student_view:
        yield SUMMARY_HEADER
        for row in _final(rows):
            yield _summary_row(row)
    else:
        yield GRADE_HEADER
        for row in rows:
            if row["final_score"] is not None:
                yield _safe([row["student_no"], row["student_name"], row["class_name"], row["assignment"],
                             row["submission_count"], row["final_score"]])


def _final(rows):
    # _collect orders by submission time and id. Pick the last attempt before filtering.
    latest = {row["key"]: row for row in rows}
    return [row for row in latest.values() if row["status"] in FINAL and row["score"] != ""]


def _safe(values):
    return ["'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
            for v in values]


def _conclusion(stage):
    if stage["deducted"]:
        return f"扣 {stage['deducted']} 分"
    if stage["ok"]:
        return "通过"
    return "建议修改" if stage["stage"] == "quality" else "未通过"


def _summary_row(row: dict) -> list:
    summary = "；".join(f"{item.stage}:{_conclusion(stage_out(item, row['student_view']))}" for item in row["stages"])
    return _safe([
        row["student_no"], row["student_name"], row["class_name"], row["assignment"],
        row["submitted_at"], row["status"], row["score"], row["comment"], summary,
    ])


def combined_grades(db, job, requester, rows):
    """One row per student and period. Use the scale in effect at submission time."""
    if job.scope == "assignment":
        return []
    student = requester.role == "student"
    scope = ClassRoom.id == requester.class_id if student else class_scope(db, requester, ClassRoom.id)
    rooms = db.query(ClassRoom).filter(scope)
    if job.scope == "class":
        rooms = rooms.filter(ClassRoom.id.in_(job.ids_json or []))
    names = {c.id: c.name for c in rooms}
    users = db.query(User).filter(User.class_id.in_(names), User.role == "student")
    if student:
        users = users.filter_by(id=requester.id)
    periods = {}
    for p in db.query(ProjectPeriod).filter(ProjectPeriod.class_id.in_(names)).order_by(ProjectPeriod.start):
        periods.setdefault(p.class_id, []).append(p)
    scores = {}
    for row in _final(rows):
        scores.setdefault((row["key"][0], row["class_id"]), []).append(row["score"])
    latest = ranked_projects(db, Project.class_id.in_(names), Project.student_id == requester.id if student else True)
    projects = {(p.student_id, p.class_id, p.period_id): (p, count)
                for p, count in db.query(Project, latest.c.total).join(latest, latest.c.id == Project.id)
                .filter(latest.c.pos == 1)}
    result = [["学号", "姓名", "班级", "平时已确认题数", "平时已确认均分", "大作业批次", "提交次数",
               "发布状态", "正式得分", "满分", "教师意见"]]
    for u in users.order_by(User.class_id, User.student_no):
        key = (u.id, u.class_id)
        marks = scores.get(key, [])
        course = [u.student_no or "", u.name, names[u.class_id], len(marks),
                  round(sum(marks) / len(marks), 2) if marks else ""]
        batches = list(periods.get(u.class_id, []))
        # Retain actual historical grades without treating retired formats as missing work.
        batches = [p for p in batches if p.format == "practice" or (*key, p.id) in projects]
        if not batches or (*key, None) in projects:
            batches.append(None)
        for period in batches:
            p, count = projects.get((*key, period.id if period else None), (None, 0))
            review = (p.review or {}) if p else {}
            status = ("已发布" if review else "判研异常" if p and p.status == "error" else "未发布" if p
                      else "未交" if period else "无批次")
            maximum = (p.snapshot.get("maxScore", 100) if p else
                       rubric_maximum(period.rubric) if period else "")
            result.append(_safe([*course, period.name if period else ("历史提交" if p else ""), count,
                                 status, p.score if review else "", maximum, review.get("comment", "")]))
    return result


def _write_xlsx(rows: list[dict], path: Path, *, student_view=False, combined=None) -> None:
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("成绩汇总")
    for values in _grades(rows, student_view):
        sheet.append(values)
    history = workbook.create_sheet("全部提交" if student_view else "最新提交含暂定分")
    history.append(SUMMARY_HEADER if student_view else [*SUMMARY_HEADER, "提交次数"])
    for row in rows:
        values = _summary_row(row)
        if not student_view:
            values.append(row["submission_count"])
        history.append(values)

    detail = workbook.create_sheet("判研明细")
    detail.append(DETAIL_HEADER)
    for row in rows:
        for stage in row["stages"]:
            feedback = stage_out(stage, row["student_view"])
            detail.append(_safe([
                row["student_no"], row["student_name"], row["assignment"],
                stage.stage, _conclusion(feedback), feedback["report"],
            ]))
    if combined:
        grades = workbook.create_sheet("班级综合成绩")
        grades.freeze_panes = "D2"
        for col, width in zip("ABCDEFGHIJK", [18, 16, 25, 18, 18, 32, 14, 16, 14, 10, 55]):
            grades.column_dimensions[col].width = width
        for values in combined:
            grades.append(values)
    workbook.save(path)


def _write_csv(rows: list[dict], path: Path, *, student_view=False) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerows(_grades(rows, student_view))


def _write_zip(rows: list[dict], path: Path, *, student_view=False, combined=None) -> None:
    csv_path = path.with_suffix(".csv")
    _write_csv(rows, csv_path, student_view=student_view)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(csv_path, arcname="grade-summary.csv")
        if combined:
            with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
                csv.writer(handle).writerows(combined)
            archive.write(csv_path, arcname="combined-grades.csv")
    csv_path.unlink(missing_ok=True)


def _file_part(value, limit):
    clean = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", value or "").strip(" .")
    return clean[:limit].rstrip(" .") or "未命名"


def _write_project_zip(db, job, teacher, path):
    if teacher.role != "teacher" or not teacher.teacher_approved or job.format != "zip":
        raise ValueError("需要教师权限并使用 ZIP 格式")
    if job.content not in ("originals", "reports", "both"):
        raise ValueError("无效的导出内容")
    rows = (export_projects(db, teacher, job.scope, job.ids_json)
            .order_by(ClassRoom.name, Project.period_id, User.student_no, Project.id).all())
    if not rows or (job.scope == "project" and len(rows) != len(job.ids_json)):
        raise ValueError("提交已更新，请重新选择")
    manifest = io.StringIO(newline="")
    index = csv.writer(manifest)
    index.writerow(["班级", "大作业批次", "学号", "姓名", "学生题目", "提交次数", "最新提交时间",
                    "评分状态", "正式得分", "满分", "原件路径", "评分报告路径"])
    progress = 20
    with zipfile.ZipFile(path, "w", allowZip64=True) as archive:
        for number, (project, student, room, count) in enumerate(rows, 1):
            row = summary(project, student, room, count, teacher=True)
            period = row["periodName"] or "历史提交"
            folder = f"班级-{_file_part(room, 32)}/批次-{_file_part(period, 40)}"
            stem = "_".join([f"{number:04d}", _file_part(student.student_no or student.account, 24),
                             _file_part(student.name, 16), _file_part(project.title, 26), f"第{count}次"])
            original = report = ""
            ready = project.status in ("passed", "needs_review")
            status = ("教师已发布" if project.review else "AI 暂定" if ready else
                      "判研异常" if project.status == "error" else "判研中")
            if job.content in ("originals", "both"):
                original = f"{folder}/{stem}_原件.docx"
                archive.writestr(original, project.document)
            if job.content in ("reports", "both"):
                if ready and project.report:
                    data = effective_report(project, student.student_no, annotate=False)
                    report = f"{folder}/{stem}_评分报告.docx"
                    archive.writestr(report, teacher_docx(row, data))
                else:
                    report = "报告尚未生成" if not ready else "未找到评分记录"
            index.writerow(_safe([room, period, student.student_no or "", student.name, project.title,
                                  count, row["submittedAt"], status, project.score if project.review else "",
                                  row["maxScore"], original, report]))
            # Only keep one student's deferred Word file and grading evidence in memory.
            db.expire(project, ["document", "report"])
            current = 20 + number * 75 // len(rows)
            if current >= progress + 5:
                updated = db.query(ExportJob).filter_by(id=job.id, owner=job.owner, status="running").update(
                    {"progress": current}, synchronize_session=False)
                if not updated:
                    raise RuntimeError("导出任务已取消")
                db.commit()
                progress = current
        archive.writestr("导出清单.csv", manifest.getvalue().encode("utf-8-sig"), compress_type=zipfile.ZIP_DEFLATED)


def process(job_id: str, owner: str | None = None) -> None:
    settings = get_settings()
    db = SessionLocal()
    try:
        job = db.get(ExportJob, job_id)
        if job is None or job.owner != owner:
            return
        job.status = "running"
        job.progress = 20
        db.commit()

        requester = db.get(User, job.requested_by)
        if requester is None:
            raise ValueError("导出发起人不存在")
        if requester.platform_admin or requester.role not in ("teacher", "student"):
            raise ValueError("仅教师和学生可导出成绩")
        directory = Path(settings.export_dir)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{job.id}.{job.format}"
        with TemporaryDirectory(dir=directory) as temp:
            staged = Path(temp) / path.name
            if job.content != "grades":
                _write_project_zip(db, job, requester, staged)
            else:
                rows = _collect(db, job, requester)
                writer = {"xlsx": _write_xlsx, "csv": _write_csv, "zip": _write_zip}[job.format]
                extra = {} if job.format == "csv" else {"combined": combined_grades(db, job, requester, rows)}
                writer(rows, staged, student_view=requester.role == "student", **extra)

            db.refresh(job, with_for_update=True)
            if job.owner != owner or job.status != "running":
                return
            staged.replace(path)
        job.owner = None
        job.file_path = str(path)
        # Student files generated before review gating may contain provisional marks.
        job.reviewed_only = requester.role == "student"
        job.status = "done"
        job.progress = 100
        db.commit()
    except Exception as exc:
        logging.getLogger(__name__).warning("Export %s failed (%s)", job_id, type(exc).__name__)
        db.rollback()
        job = db.get(ExportJob, job_id, populate_existing=True, with_for_update=True)
        if job is not None and job.owner == owner:
            job.owner = None
            job.status = "error"
            job.progress = 0
            job.file_path = None
            db.commit()
    finally:
        db.close()
