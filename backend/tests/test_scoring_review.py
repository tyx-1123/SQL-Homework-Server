import unittest
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.database import engine, get_db
from app.main import app
from app.services import grading, langgraph_flow
from app.services.exporter import _collect, _final, _write_xlsx
from app.models import Assignment, ClassRoom, ExportJob, GradingStage, GradingTask, Submission, User
from app.security import create_token, hash_password


class ScoringReviewChecks(unittest.TestCase):
    def setUp(self):
        self.connection = engine.connect()
        self.transaction = self.connection.begin()
        self.db = Session(bind=self.connection, join_transaction_mode="create_savepoint")
        self.teacher = User(account=uuid.uuid4().hex, name="评分教师", role="teacher", password_hash="unused")
        self.db.add(self.teacher)
        self.db.flush()
        self.headers = {"Authorization": f"Bearer {create_token(self.teacher.id, 'teacher')}"}
        room = ClassRoom(teacher_id=self.teacher.id, name=f"评分测试-{uuid.uuid4().hex[:8]}")
        self.db.add(room)
        self.db.flush()
        student = User(account=f"score_{uuid.uuid4().hex[:10]}", name="评分学生", role="student",
                       student_no="TEST", class_id=room.id, password_hash=hash_password("test-password"))
        self.db.add(student)
        self.db.flush()
        assignment = Assignment(title="评分测试", requirement="返回 1", class_id=room.id)
        self.db.add(assignment)
        self.db.flush()
        submission = Submission(assignment_id=assignment.id, student_id=student.id,
                                sql_text="SELECT 1", status="failed_requirement", score=32)
        self.db.add(submission)
        self.db.flush()
        task = GradingTask(submission_id=submission.id, status="done")
        self.db.add(task)
        self.db.flush()
        self.db.add(GradingStage(task_id=task.id, stage="requirement", ok=False, report="未满足题目要求"))
        self.db.commit()
        self.submission_id = submission.id

        def test_db():
            yield self.db

        app.dependency_overrides[get_db] = test_db
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.clear()
        self.db.close()
        self.transaction.rollback()
        self.connection.close()

    def test_student_assignment_only_counts_own_submissions(self):
        first = self.db.get(Submission, self.submission_id)
        assignment = self.db.get(Assignment, first.assignment_id)
        other = User(account=uuid.uuid4().hex, name="同班学生", role="student",
                     class_id=assignment.class_id, password_hash="unused")
        self.db.add(other)
        self.db.flush()
        self.db.add(Submission(assignment_id=assignment.id, student_id=first.student_id,
                               sql_text="SELECT 2", status="passed", score=100,
                               submitted_at=first.submitted_at + timedelta(seconds=1)))
        self.db.commit()
        path = f"/api/v1/assignments/{assignment.id}"
        for student_id, count, status in [(first.student_id, 2, "needs_review"), (other.id, 0, None)]:
            headers = {"Authorization": f"Bearer {create_token(student_id, 'student')}"}
            detail = self.client.get(path, headers=headers).json()
            listing = self.client.get("/api/v1/assignments", headers=headers).json()
            self.assertEqual(listing, [detail])
            self.assertEqual((detail["submissionCount"], detail["myStatus"]), (count, status))
            self.assertEqual(detail["submitted"], bool(count))
        teacher = self.client.get(path, headers=self.headers).json()
        self.assertEqual((teacher["submissionCount"], teacher["passRate"]), (2, 0.5))
        rooms = self.client.get("/api/v1/classes", headers=self.headers).json()
        room = next(item for item in rooms if item["id"] == assignment.class_id)
        self.assertEqual((room["studentCount"], room["assignmentCount"], room["passRate"]), (2, 1, 0.5))
        students = self.client.get(f"/api/v1/classes/{assignment.class_id}/students", headers=self.headers).json()
        self.assertEqual({s["id"]: s["totalScore"] for s in students}, {first.student_id: 100, other.id: 0})
        self.assertEqual({s["id"]: s["submissionCount"] for s in students}, {first.student_id: 2, other.id: 0})

    def test_report_and_export_use_latest_task_and_student_fields(self):
        submission = self.db.get(Submission, self.submission_id)
        student = self.db.get(User, submission.student_id)
        submission.reviewed_at = datetime.now()
        task = GradingTask(submission_id=submission.id, status="done",
                           created_at=datetime.now() + timedelta(minutes=1))
        self.db.add(task)
        self.db.flush()
        self.db.add(GradingStage(task_id=task.id, stage="execution", ok=True, report="最新结果"))
        self.db.commit()
        headers = {"Authorization": f"Bearer {create_token(student.id, 'student')}"}
        path = "/api/v1/submissions"
        page = self.client.get(path, params={"classId": student.class_id, "pageSize": 1}, headers=headers).json()
        mine = self.client.get(path, params={"mine": True}, headers=headers).json()
        detail = self.client.get(f"{path}/{submission.id}", headers=headers).json()
        self.assertEqual(page["list"], [detail])
        self.assertEqual(mine, [detail])
        self.assertEqual(detail["assignmentId"], submission.assignment_id)
        self.assertEqual([stage["report"] for stage in detail["stages"]], ["最新结果"])
        rows = _collect(self.db, ExportJob(scope="term"), student)
        self.assertEqual([[s.report for s in row["stages"]] for row in rows], [["最新结果"]])

    @patch("app.routers.assignments.preview_reference_sql")
    def test_reference_sql_only_revalidated_when_changed(self, preview):
        submission = self.db.get(Submission, self.submission_id)
        assignment = self.db.get(Assignment, submission.assignment_id)
        payload = {"classId": assignment.class_id, "title": "测试", "referenceSql": "SELECT 1"}
        path = "/api/v1/assignments"
        created = self.client.post(path, json=payload, headers=self.headers)
        self.assertEqual(created.status_code, 200, created.text)
        path += "/" + created.json()["id"]
        payload["title"] = "修改标题"
        self.assertEqual(self.client.patch(path, json=payload, headers=self.headers).status_code, 200)
        preview.assert_called_once_with("SELECT 1")
        preview.side_effect = ValueError("无效脚本")
        payload["referenceSql"] = "SELECT invalid"
        self.assertEqual(self.client.patch(path, json=payload, headers=self.headers).status_code, 422)
        self.assertEqual(self.client.get(path, headers=self.headers).json()["referenceSql"], "SELECT 1")

    def _student(self):
        submission = self.db.get(Submission, self.submission_id)
        headers = {"Authorization": f"Bearer {create_token(submission.student_id, 'student')}"}
        return submission, headers

    def test_teacher_latest_per_student_and_assignment_before_filters_and_paging(self):
        first, headers = self._student()
        student = self.db.get(User, first.student_id)
        other = User(account=uuid.uuid4().hex, name="同班学生", class_id=student.class_id, password_hash="unused")
        extra = Assignment(title="另一题", class_id=student.class_id)
        self.db.add_all([other, extra])
        self.db.flush()
        first.status = "needs_review"
        first.submitted_at = datetime.now().replace(microsecond=0)
        dashboard = "/api/v1/stats/dashboard"
        before = self.client.get(dashboard, headers=self.headers).json()
        def attempt(offset, student_id, assignment_id, status):
            return Submission(student_id=student_id, assignment_id=assignment_id, status=status,
                              submitted_at=first.submitted_at + timedelta(microseconds=offset),
                              sql_text=f"SELECT {offset}")
        failed = attempt(1, student.id, first.assignment_id, "error")
        last = attempt(2, student.id, first.assignment_id, "passed")
        second = attempt(3, other.id, first.assignment_id, "queued")
        third = attempt(4, student.id, extra.id, "grading")
        self.db.add_all([failed, last, second, third])
        self.db.commit()
        path = "/api/v1/submissions"
        def listing(**params):
            return self.client.get(path, headers=self.headers, params={"classId": student.class_id, **params}).json()
        page = listing()
        self.assertEqual(page["total"], 3)
        self.assertEqual([(s["id"], s["submissionCount"]) for s in page["list"]],
                         [(third.id, 1), (second.id, 1), (last.id, 3)])
        self.assertEqual(listing(status="needs_review")["total"], 0)
        self.assertEqual(listing(status="unpublished")["list"], [page["list"][2]])
        self.assertEqual(listing(status="error")["total"], 0)
        self.assertEqual(listing(keyword="TEST", assignmentId=first.assignment_id)["list"], page["list"][2:])
        paged = listing(pageSize=1, page=2, assignmentId=first.assignment_id)
        self.assertEqual((paged["total"], paged["list"]), (2, page["list"][2:]))
        after = self.client.get(dashboard, headers=self.headers).json()
        self.assertEqual(after["pendingReviews"], before["pendingReviews"])
        self.assertEqual(after["gradingErrors"], before["gradingErrors"])
        self.assertEqual(after["totalSubmissions"], before["totalSubmissions"] + 4)
        self.assertEqual(self.client.get(f"{path}/{last.id}", headers=self.headers).json(), page["list"][2])
        self.assertEqual(self.client.get(f"{path}/{first.id}", headers=self.headers).status_code, 409)
        self.assertEqual(self.client.patch(f"{path}/{first.id}/review", headers=self.headers,
                                           json={"score": 35}).status_code, 409)
        self.assertEqual(self.client.post(f"/api/v1/grading/tasks/retry/{failed.id}", headers=self.headers).status_code, 409)
        reviewed = self.client.patch(f"{path}/{last.id}/review", headers=self.headers, json={"score": 86})
        self.assertEqual(reviewed.json()["submissionCount"], 3)
        self.assertEqual(listing(status="unpublished")["total"], 0)
        self.assertEqual(self.client.get(dashboard, headers=self.headers).json()["pendingReviews"],
                         after["pendingReviews"] - 1)
        mine = self.client.get(path, headers=headers, params={"mine": True}).json()
        self.assertEqual([s["id"] for s in mine], [third.id, last.id, failed.id, first.id])
        self.assertEqual(self.client.get(f"{path}/{first.id}", headers=headers).status_code, 200)

    def test_teacher_cannot_open_student_history_export(self):
        first, headers = self._student()
        export = ExportJob(scope="term", requested_by=first.student_id, format="xlsx")
        self.db.add(export)
        self.db.commit()
        path = "/api/v1/exports"
        self.assertEqual(self.client.get(f"{path}/{export.id}", headers=headers).status_code, 200)
        self.assertEqual(self.client.get(f"{path}/{export.id}/download", headers=self.headers).status_code, 403)
        jobs = self.client.get(path, headers=self.headers).json()
        self.assertNotIn(export.id, [job["jobId"] for job in jobs])

    def test_teacher_export_never_falls_back_to_old_grade(self):
        first, _ = self._student()
        first.status, first.score, first.teacher_comment = "passed", 96, "旧批注"
        self.db.add(Submission(student_id=first.student_id, assignment_id=first.assignment_id, sql_text="SELECT 2",
                               submitted_at=first.submitted_at + timedelta(seconds=1),
                               status="needs_review", score=52, teacher_comment="最新批注"))
        self.db.commit()
        job = ExportJob(scope="assignment", ids_json=[first.assignment_id])
        rows = _collect(self.db, job, self.teacher)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["stages"], [])
        with TemporaryDirectory() as folder:
            path = Path(folder) / "test.xlsx"
            _write_xlsx(rows, path)
            wb = load_workbook(path)
            self.assertEqual(len(list(wb["成绩汇总"].values)), 1)
            latest = list(wb["最新提交含暂定分"].values)
            self.assertEqual(len(latest), 2)
            self.assertEqual(latest[1][6:9], (52, "最新批注", None))
            self.assertEqual(latest[1][-1], 2)
            self.assertEqual(wb["判研明细"].max_row, 1)
            wb.close()

    @patch("app.services.langgraph_flow.is_configured", return_value=True)
    def test_atomic_submit_retry_and_snapshot(self, configured):
        submission, headers = self._student()
        assignment = self.db.get(Assignment, submission.assignment_id)
        assignment.reference_sql = "SELECT 42"
        self.db.commit()
        payload = {"sqlText": "SELECT 1", "assignmentId": assignment.id, "requestId": uuid.uuid4().hex}
        path = "/api/v1/submissions"
        created = self.client.post(path, json=payload, headers=headers)
        self.assertEqual(created.status_code, 200, created.text)
        retry = self.client.post(path, json=payload, headers=headers)
        self.assertEqual(retry.json(), created.json())
        params = {"assignmentId": assignment.id}
        page = self.client.get(path, params=params, headers=self.headers).json()
        self.assertEqual((page["total"], page["list"][0]["submissionCount"]), (1, 2))
        self.assertEqual(self.db.query(GradingTask).filter_by(submission_id=created.json()["id"]).count(), 1)
        assignment.reference_sql = "SELECT 2"
        self.db.commit()
        task = self.db.get(GradingTask, created.json()["taskId"])
        self.assertEqual(task.snapshot["reference_sql"], "SELECT 42")
        self.assertEqual(task.status, "queued")
        second = self.client.post(path, json={**payload, "requestId": uuid.uuid4().hex}, headers=headers)
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(second.json()["submissionCount"], 3)
        latest = self.client.get(path, params=params, headers=self.headers).json()
        self.assertEqual([s["id"] for s in latest["list"]], [second.json()["id"]])
        payload["sqlText"] = "SELECT 2"
        self.assertEqual(self.client.post(path, json=payload, headers=headers).status_code, 409)

    def test_latest_confirmed_score_matches_class_and_export(self):
        s, headers = self._student()
        student = self.db.get(User, s.student_id)
        for i, (points, status) in enumerate([(90, "passed"), (59, "needs_review"), (45, "failed_sql")], 1):
            self.db.add(Submission(student_id=s.student_id, assignment_id=s.assignment_id, sql_text="SELECT 1",
                                   score=points, status=status, reviewed_at=datetime.now() if i == 3 else None,
                                   submitted_at=s.submitted_at + timedelta(seconds=i)))
        self.db.commit()
        data = self.client.get("/api/v1/submissions/scores/mine", headers=headers).json()
        self.assertEqual(data[s.assignment_id], {"score": 45, "passed": False})
        self.assertEqual([r["score"] for r in _final(_collect(self.db, ExportJob(scope="term"), student))], [45])
        totals = self.client.get(f"/api/v1/classes/{student.class_id}/students", headers=self.headers).json()
        self.assertEqual(totals[0]["totalScore"], 45)

    def test_student_can_only_see_reviewed_attempts(self):
        submission, headers = self._student()
        task = self.db.query(GradingTask).filter_by(submission_id=submission.id).one()
        stage = self.db.query(GradingStage).filter_by(task_id=task.id).one()
        stage.ok, stage.report = True, "评分依据"
        submission.status, submission.score = "passed", 93
        submission.ai_raw = {"score_total": 93, "score_breakdown": {"requirement": 40}}
        submission.teacher_comment = "未发布批注"
        self.db.commit()
        root = "/api/v1/submissions"
        detail = root + "/" + submission.id
        tasks = "/api/v1/grading/tasks"
        task_url = tasks + "/" + task.id
        for url in [root, root + "?mine=true", detail, task_url]:
            response = self.client.get(url, headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            data = response.json()
            row = data["list"][0] if url == root else data[0] if isinstance(data, list) else data
            self.assertEqual(row.get("submissionStatus", row["status"]), "needs_review")
            self.assertIsNone(row["score"])
            self.assertIsNone(row.get("outputs"))
            self.assertIsNone(row.get("teacherComment"))
            self.assertIsNone(row.get("aiRaw"))
            self.assertEqual(row["stages"], [])
        self.assertEqual(self.client.post(tasks, headers=headers, json={"submissionId": submission.id}).json(), row)
        self.assertEqual(self.client.get(root + "?status=passed", headers=headers).json()["total"], 0)
        self.assertEqual(self.client.get(root + "?status=needs_review", headers=headers).json()["total"], 1)
        self.assertEqual(self.client.get(root + "/scores/mine", headers=headers).json(), {})
        self.assertEqual(self.client.get(detail, headers=self.headers).json()["score"], 93)
        result = self.client.patch(detail + "/review", headers=self.headers, json={"score": 95, "comment": "已确认"})
        self.assertTrue(result.json()["published"])
        released = self.client.get(detail, headers=headers).json()
        self.assertEqual((released["score"], released["teacherComment"], released["status"]), (95, "已确认", "passed"))
        self.assertEqual(self.client.get(task_url, headers=headers).json()["score"], 95)
        mine = root + "/scores/mine"
        self.assertEqual(self.client.get(mine, headers=headers).json()[submission.assignment_id]["score"], 95)
        self.db.add(Submission(assignment_id=submission.assignment_id, student_id=submission.student_id,
                               sql_text="SELECT 2", status="passed", score=98,
                               submitted_at=submission.submitted_at + timedelta(seconds=1)))
        self.db.commit()
        self.assertEqual(self.client.get(mine, headers=headers).json(), {})
        self.assertEqual([s["score"] for s in self.client.get(root + "?mine=true", headers=headers).json()], [None, 95])
        self.assertEqual(_final(_collect(self.db, ExportJob(scope="term"), self.db.get(User, submission.student_id))), [])

    def test_unreviewed_grades_are_hidden_in_exports_and_old_downloads(self):
        submission, headers = self._student()
        student = self.db.get(User, submission.student_id)
        submission.teacher_comment = "未发布批注"
        legacy = ExportJob(scope="term", format="xlsx", requested_by=student.id, status="done", file_path="old.xlsx")
        self.db.add(legacy)
        self.db.commit()
        jobs = "/api/v1/exports"
        self.assertEqual(self.client.get(jobs, headers=headers).json(), [])
        self.assertEqual(self.client.get(f"{jobs}/{legacy.id}/download", headers=headers).status_code, 410)
        rows = _collect(self.db, legacy, student)
        self.assertEqual(_final(rows), [])
        self.assertEqual(rows[0]["status"], "needs_review")
        self.assertEqual((rows[0]["score"], rows[0]["comment"], rows[0]["stages"]), ("", "", []))
        with TemporaryDirectory() as folder:
            path = Path(folder) / "new.xlsx"
            _write_xlsx(rows, path, student_view=True)
            wb = load_workbook(path)
            self.assertEqual(wb["成绩汇总"].max_row, 1)
            self.assertEqual(wb["判研明细"].max_row, 1)
            self.assertEqual(list(wb["全部提交"].values)[1][5:], ("needs_review", None, None, None))
            wb.close()

    def test_student_does_not_receive_reference_details(self):
        submission, headers = self._student()
        task = self.db.query(GradingTask).filter_by(submission_id=submission.id).one()
        submission.reviewed_at = datetime.now()
        submission.ai_raw = {"report": "private-value", "cases": [{"report": "private-value"}]}
        self.db.add(GradingStage(task_id=task.id, stage="image_match", ok=False, report="private-value"))
        self.db.commit()
        for path in [f"grading/tasks/{task.id}", f"submissions/{submission.id}", "submissions?mine=true"]:
            response = self.client.get("/api/v1/" + path, headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("private-value", response.text)
            self.assertIn("private-value", self.client.get("/api/v1/" + path.split("?")[0], headers=self.headers).text)

    @patch("app.services.langgraph_flow.is_configured", return_value=True)
    def test_teacher_retry_orphan_once(self, configured):
        submission, headers = self._student()
        assignment = self.db.get(Assignment, submission.assignment_id)
        assignment.reference_sql = "SELECT 1"
        orphan = Submission(student_id=submission.student_id, assignment_id=submission.assignment_id,
                            sql_text="SELECT 1", status="error",
                            submitted_at=submission.submitted_at + timedelta(microseconds=1))
        self.db.add(orphan)
        self.db.commit()
        path = "/api/v1/grading/tasks/retry/" + orphan.id
        self.assertEqual(self.client.post(path, headers=headers).status_code, 403)
        self.assertEqual(self.client.post(path, headers=self.headers).status_code, 200)
        self.assertEqual(self.client.post(path, headers=self.headers).status_code, 409)

    def test_worker_retries_transient_failures_only_with_current_lease(self):
        task = self.db.query(GradingTask).filter_by(submission_id=self.submission_id).one()
        task.owner, task.attempts, task.status = "active", 1, "running"
        self.db.commit()
        def session():
            return Session(bind=self.connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
        with patch.object(grading, "SessionLocal", session), patch.object(grading.student_context, "build", return_value="test"), \
                patch.object(langgraph_flow, "run", side_effect=langgraph_flow.TransientError("busy")) as run:
            grading.process(task.id, "expired")
            run.assert_not_called()
            grading.process(task.id, "active")
            self.db.refresh(task)
            self.assertEqual(task.status, "queued")
            self.assertIsNone(task.owner)
            self.assertIsNotNone(task.available_at)

    @patch("app.routers.assignments.preview_reference_sql")
    def test_batch_rubric_and_student_isolation(self, preview):
        submission, headers = self._student()
        assignment = self.db.get(Assignment, submission.assignment_id)
        other = ClassRoom(name=uuid.uuid4().hex, teacher_id=self.teacher.id)
        self.db.add(other)
        self.db.commit()
        body = {"classIds": [assignment.class_id, other.id],
                "assignment": {"title": "unit", "classId": assignment.class_id,
                               "referenceSql": "SELECT n FROM data",
                               "gradingConfig": {"fixtures": ["CREATE TABLE data(n INT)"], "topic": "query"}}}
        result = self.client.post("/api/v1/assignments/batch", headers=self.headers, json=body)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(len(result.json()), 2)
        preview.assert_called_once()
        self.assertEqual(result.json()[0]["gradingConfig"]["weights"]["quality"], 10)
        public = self.client.get("/api/v1/assignments", headers=headers)
        self.assertNotIn("CREATE TABLE data", public.text)
        self.assertNotIn("SELECT n", public.text)
        body["assignment"]["gradingConfig"]["weights"] = {"quality": 20}
        self.assertEqual(self.client.post("/api/v1/assignments/batch", headers=self.headers, json=body).status_code, 422)

    def test_lowering_grade_or_confirming_missing_reason_requires_comment(self):
        submission, _ = self._student()
        endpoint = f"/api/v1/submissions/{submission.id}/review"
        for raw, score in [({}, 25), ({"missing_deduction_reason": True}, 32)]:
            submission.ai_raw = raw
            self.db.commit()
            res = self.client.patch(endpoint, json={"score": score, "comment": "  "}, headers=self.headers)
            self.assertEqual(res.status_code, 422)
            self.assertIn("扣分原因", res.json()["detail"])
        res = self.client.patch(endpoint, json={"score": 25, "comment": "缺少分组条件"}, headers=self.headers)
        self.assertEqual(res.status_code, 200)

    def test_requirement_failure_cannot_pass_teacher_review(self):
        endpoint = f"/api/v1/submissions/{self.submission_id}/review"
        over = self.client.patch(endpoint, json={"score": 60, "comment": "复核"}, headers=self.headers)
        self.assertEqual(over.status_code, 422, over.text)
        forced = self.client.patch(endpoint, json={"score": 50, "comment": "复核", "status": "passed"}, headers=self.headers)
        self.assertEqual(forced.status_code, 422, forced.text)
        accepted = self.client.patch(endpoint, json={"score": 59, "comment": "已复核"}, headers=self.headers)
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual((accepted.json()["score"], accepted.json()["status"]), (59, "failed_requirement"))

    def test_done_task_returns_numeric_score_and_breakdown(self):
        task = self.db.query(GradingTask).filter(GradingTask.submission_id == self.submission_id).first()
        submission = self.db.get(Submission, self.submission_id)
        submission.ai_raw = {"score_breakdown": {"sql_audit": 10, "requirement": 22,
                                                   "execution": 0, "image_match": 0},
                             "score_total": 32}
        self.db.commit()
        response = self.client.get(f"/api/v1/grading/tasks/{task.id}", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["submissionStatus"], "failed_requirement")
        self.assertEqual(response.json()["score"], 32)
        self.assertEqual(response.json()["outputs"]["score_total"], 32)
        existing = self.client.post("/api/v1/grading/tasks", json={"submissionId": self.submission_id},
                                    headers=self.headers)
        self.assertEqual(existing.json(), response.json())

    @patch("app.services.grading.student_context.build", return_value="test")
    @patch("app.services.grading.langgraph_flow.run")
    def test_low_scores_await_review_and_keep_the_reason(self, run, _context):
        task_id = self.db.query(GradingTask.id).filter_by(submission_id=self.submission_id).scalar()
        path = f"/api/v1/submissions/{self.submission_id}"

        def session():
            return Session(bind=self.connection, join_transaction_mode="create_savepoint", expire_on_commit=False)

        for stage, reason, points in [("sql_audit", "failed_sql", 0),
                                      ("requirement", "failed_requirement", 32),
                                      ("execution", "failed_execution", 55)]:
            with self.subTest(stage=stage), patch.object(grading, "SessionLocal", session):
                run.return_value = {"status": reason, "score": points, "outputs": {},
                                    "stages": [{"stage": stage, "ok": False, "report": reason}]}
                self.db.commit()
                grading.process(task_id)
                item = self.client.get(path, headers=self.headers).json()
                self.assertEqual((item["status"], item["score"]), ("needs_review", points))
                self.assertEqual(item["stages"][0]["stage"], stage)
                review = self.client.patch(path + "/review", json={"score": points}, headers=self.headers)
                self.assertEqual(review.json()["status"], reason)

    def test_image_mismatch_is_pending_until_teacher_reviews_it(self):
        task = self.db.query(GradingTask).filter(GradingTask.submission_id == self.submission_id).first()
        requirement_stage = self.db.query(GradingStage).filter(
            GradingStage.task_id == task.id, GradingStage.stage == "requirement"
        ).one()
        requirement_stage.ok = True
        self.db.add(GradingStage(task_id=task.id, stage="image_match", ok=False, report="结果不一致"))
        submission = self.db.get(Submission, self.submission_id)
        submission.status = "needs_review"
        submission.score = 59
        self.db.commit()
        endpoint = f"/api/v1/submissions/{self.submission_id}/review"
        reviewed = self.client.patch(endpoint, json={"score": 48, "comment": "已核实结果不同"}, headers=self.headers)
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        self.assertEqual((reviewed.json()["score"], reviewed.json()["status"]), (48, "failed_image"))


if __name__ == "__main__":
    unittest.main()
