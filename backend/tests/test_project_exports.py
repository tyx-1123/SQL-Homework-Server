import csv
import unittest
from datetime import datetime, timedelta
from io import BytesIO, StringIO
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.database import engine, get_db
from app.main import app
from app.models import ClassRoom, ExportJob, Project, ProjectPeriod, User
from app.security import create_token
from app.services import exporter, langgraph_flow


def headers(user):
    return {"Authorization": "Bearer " + create_token(user.id, user.role)}


class ProjectExportTests(unittest.TestCase):
    url = "/api/v1/exports"

    def setUp(self):
        connection = engine.connect()
        self.addCleanup(connection.close)
        self.addCleanup(connection.begin().rollback)
        self.factory = sessionmaker(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)

        def test_db():
            with self.factory() as db:
                yield db

        app.dependency_overrides[get_db] = test_db
        self.addCleanup(app.dependency_overrides.pop, get_db)
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        with self.factory.begin() as db:
            self.teacher, self.other = [User(account=uuid4().hex, name="教师", role="teacher", password_hash="unused")
                                        for _ in range(2)]
            db.add_all([self.teacher, self.other])
            db.flush()
            self.room = ClassRoom(name="数据库设计/" + uuid4().hex[:8], teacher_id=self.teacher.id)
            db.add(self.room)
            db.flush()
            now = datetime.now()
            self.period = ProjectPeriod(name="春季综合实践", class_id=self.room.id, attempts=2, format="practice",
                                        start=now-timedelta(days=3), deadline=now+timedelta(days=1))
            self.students = [User(account=uuid4().hex, name="同名学生", student_no=uuid4().hex[:10],
                                  class_id=self.room.id, role="student", password_hash="unused") for _ in range(3)]
            db.add_all([self.period, *self.students])
            db.flush()

            def attempt(student, title, status, days):
                source = Document()
                source.add_paragraph(title)
                buf = BytesIO()
                source.save(buf)
                finished = status != "running"
                return Project(class_id=self.room.id, period_id=self.period.id, student_id=student.id,
                               request_id=uuid4().hex, fingerprint=uuid4().hex, setup_sql="", title=title,
                               created_at=now-timedelta(days=days), document=buf.getvalue(), status=status,
                               snapshot={"count": 1, "maxScore": 90, "periodName": self.period.name},
                               score=70 if finished else None, report={
                                   "rubricVersion": "practice-custom-v1", "diagnosticVersion": 2,
                                   "score": 70, "maxScore": 90, "pending": 0, "questions": [],
                                   "chapters": [{"title": "设计", "score": 70, "weight": 90, "review": True,
                                                 "items": [{"name": "数据质量", "maximum": 90, "score": 70,
                                                            "comment": "完整", "description": "字段检查"}]}]
                               } if finished else None)

            self.old = attempt(self.students[0], "旧版", "passed", 2)
            self.current = attempt(self.students[0], "=图书/管理", "needs_review", 1)
            self.current.review = dict(revision=1, scores=[80], score=80, aiScore=70, reviewer="教师",
                                       time=now.isoformat(), comment="已核对原件")
            self.current.score = 80
            self.pending = attempt(self.students[1], "判研中", "running", 1)
            self.unpublished = attempt(self.students[2], "暂定", "passed", 1)
            db.add_all([self.old, self.current, self.pending, self.unpublished])
        self.client = TestClient(app, headers=headers(self.teacher))
        self.addCleanup(self.client.close)

    def create(self, scope, ids, content="both", user=None, fmt="zip"):
        return self.client.post(self.url, headers=headers(user or self.teacher),
                                json=dict(scope=scope, ids=ids, content=content, format=fmt))

    def download(self, create):
        self.assertEqual(create.status_code, 200, create.text)
        task = create.json()
        key = task["jobId"]
        with self.factory.begin() as db:
            job = db.get(ExportJob, key)
            job.status, job.owner = "running", "test"
        with patch.object(exporter, "SessionLocal", self.factory), patch.object(exporter, "get_settings") as config, \
             patch.object(langgraph_flow, "_judge") as judge, patch.object(langgraph_flow, "_executor") as executor:
            config.return_value.export_dir = self.folder.name
            exporter.process(key, "test")
            judge.assert_not_called()
            executor.assert_not_called()
        result = self.client.get(self.url + "/" + key).json()
        self.assertEqual((result["content"], result["status"], result["progress"]), (task["content"], "done", 100))
        url = result["fileUrl"]
        self.assertEqual(self.client.get(url, headers=headers(self.other)).status_code, 403)
        self.assertEqual(self.client.get(url, headers=headers(self.students[0])).status_code, 403)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return ZipFile(BytesIO(response.content))

    def test_period_zip_includes_only_latest_and_published_revision(self):
        with self.download(self.create("period", [self.period.id])) as archive:
            self.assertEqual(len(archive.namelist()), 6)
            manifest = csv.DictReader(StringIO(archive.read("导出清单.csv").decode("utf-8-sig")))
            rows = {row["学号"]: row for row in manifest}
            current, pending, ai = [rows[student.student_no] for student in self.students]
            self.assertEqual(current["提交次数"], "2")
            self.assertEqual(current["正式得分"], "80.0")
            self.assertEqual(current["满分"], "90")
            self.assertEqual(current["学生题目"], "'=图书/管理")
            self.assertEqual(len(current["原件路径"].split("/")), 3)
            self.assertEqual(archive.read(current["原件路径"]), self.current.document)
            report = Document(BytesIO(archive.read(current["评分报告路径"]))).element.xml
            for text in ("已核对原件", "80 / 90", "字段检查", "教师已发布"):
                self.assertIn(text, report)
            self.assertEqual(archive.read(pending["原件路径"]), self.pending.document)
            self.assertEqual(pending["评分报告路径"], "报告尚未生成")
            self.assertEqual(ai["正式得分"], "")
            self.assertIn("AI 暂定成绩", Document(BytesIO(archive.read(ai["评分报告路径"]))).element.xml)

    def test_document_selection_and_legacy_grade_zip(self):
        for scope, ids, content, count, suffix in [
            ("class", [self.room.id], "reports", 2, "_评分报告.docx"),
            ("project", [self.pending.id], "originals", 1, "_原件.docx"),
            ("term", [], "originals", 3, "_原件.docx"),
        ]:
            with self.subTest(scope=scope), self.download(self.create(scope, ids, content)) as archive:
                docs = [name for name in archive.namelist() if name.endswith(".docx")]
                self.assertEqual(len(docs), count)
                self.assertTrue(all(name.endswith(suffix) for name in docs))
        response = self.client.post(self.url, json={"scope": "term", "format": "zip"})
        with self.download(response) as archive:
            self.assertEqual(set(archive.namelist()), {"grade-summary.csv", "combined-grades.csv"})

    def test_invalid_scope_role_and_unavailable_reports(self):
        for scope, key in [("class", self.room.id), ("project", self.current.id), ("period", self.period.id)]:
            self.assertEqual(self.create(scope, [key], user=self.other).status_code, 403)
            self.assertEqual(self.create(scope, [key], user=self.students[0]).status_code, 403)
        self.assertEqual(self.create("project", [self.old.id]).status_code, 403)
        self.assertEqual(self.create("project", [self.pending.id], "reports").status_code, 422)
        self.assertEqual(self.create("period", [self.period.id], "grades").status_code, 422)
        self.assertEqual(self.create("class", [self.room.id], fmt="xlsx").status_code, 422)
        self.assertEqual(self.create("term", [], user=self.other).status_code, 422)
