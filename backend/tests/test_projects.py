import unittest
from io import BytesIO
import hashlib
import hmac
import time
from unittest.mock import patch
from uuid import uuid4

from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.database import get_db, engine
from app.main import app
from app.models import ClassRoom, Project, ProjectPeriod, User, ExportJob
from app.services.exporter import combined_grades
from datetime import datetime, timedelta
from app.security import create_token
from app.schemas import Weights
from app.services import langgraph_flow as flow, practice_criteria as criteria, project_grading
from app.services.project_difficulty import assess
from app.services.project_document import missing_initial_table, parse_legacy_project, parse_project
from executor.real_backend import (
    legacy_student_database_name, student_database, student_database_name,
    project_statements, parse_statements,
)


class StudentDatabaseNamingTests(unittest.TestCase):
    def test_student_number_is_visible_in_database_name(self):
        config = {"database": "sqlhw_students", "student_context_secret": "test-secret"}
        self.assertEqual(student_database_name(config, "20260001"), "sqlhw_students_20260001")
        self.assertTrue(student_database_name(config, "A-001").startswith("sqlhw_students_A_001_"))
        self.assertLessEqual(len(student_database_name({"database": "z" * 40}, "9" * 32)), 63)

    def test_new_and_legacy_signed_contexts_resolve_safely(self):
        config = {"database": "sqlhw_students", "student_context_secret": "test-secret"}
        student_id, student_no = "abcd1234abcd1234abcd1234abcd1234", "20260001"
        expiry = str(int(time.time()) + 60)
        payload = f"{student_id}.{student_no.encode().hex()}.{expiry}"
        signature = hmac.new(config["student_context_secret"].encode(), payload.encode(), hashlib.sha256).hexdigest()
        self.assertEqual(student_database(config, payload + "." + signature),
                         (student_id, student_database_name(config, student_no)))
        legacy = f"{student_id}.{expiry}"
        signature = hmac.new(config["student_context_secret"].encode(), legacy.encode(), hashlib.sha256).hexdigest()
        self.assertEqual(student_database(config, legacy + "." + signature),
                         (student_id, legacy_student_database_name(config, student_id)))
        with self.assertRaisesRegex(ValueError, "signature"):
            student_database(config, payload + ".invalid")


def document():
    doc = Document()
    doc.add_heading("成绩查询系统", 0)
    doc.add_heading("初始化 SQL", 1)
    doc.add_paragraph("CREATE TABLE grades(id INT);\nINSERT INTO grades VALUES(1);")
    for i in (1, 2):
        doc.add_heading(f"0{i} 统计编号", 1)
        doc.add_heading("内容", 2)
        doc.add_paragraph(f"返回编号 {i}")
        doc.add_heading("代码", 2)
        doc.add_paragraph("SELECT id\nFROM grades;")
    doc.add_heading("03 【填写题目名称】", 1)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def practice_document(blank=False):
    doc = Document()
    for text in ("综合实践报告", "1.数据建模", "2.建立数据库和关系表", "3.数据插入", "4.数据查询与统计"):
        doc.add_paragraph(text)
    for i in (1, 2):
        doc.add_paragraph(f"4.{i} 任务{i}")
        doc.add_paragraph(f"4.{i}.1 任务描述")
        if not blank:
            doc.add_paragraph(f"返回编号 {i}")
        doc.add_paragraph(f"4.{i}.2 任务实现")
        if not blank:
            doc.add_paragraph("SELECT id FROM grades;")
    doc.add_paragraph("5.权限设计")
    doc.add_paragraph("6.总结与反思")
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


class ProjectTests(unittest.TestCase):
    def test_difficulty_uses_sql_and_requirement_evidence(self):
        techniques = ["关联查询", "分组聚合", "窗口函数", "事务验证", "视图复用", "子查询或CTE", "集合运算"]
        for sql, points in [
            ("SELECT 'JOIN t GROUP BY id'; -- window function", 0),
            ("SELECT * FROM a JOIN b ON a.id=b.id; SELECT 1", 0),
            ("WITH unused AS (SELECT rank() OVER (ORDER BY score) FROM t) SELECT 1", 0),
            ("SELECT a.id FROM a JOIN b ON a.id=b.id", 2),
            ("SELECT id FROM t WHERE id IN (SELECT id FROM b)", 2),
            ("SELECT id FROM t UNION SELECT id FROM b", 2),
            ("CREATE VIEW v AS SELECT id FROM t; SELECT * FROM v", 2),
            ("SELECT a.id, COUNT(*) FROM a JOIN b ON a.id=b.id GROUP BY a.id", 5),
            ("SELECT rank() OVER (ORDER BY score) FROM t", 5),
            ("BEGIN; UPDATE t SET a=1; SELECT * FROM t; ROLLBACK", 5),
            ("BEGIN; UPDATE t SET a=1; SELECT * FROM b; ROLLBACK", 0),
        ]:
            with self.subTest(sql=sql):
                self.assertEqual(assess(sql, techniques, "passed")["points"], points)
                self.assertEqual(assess(sql, [], "passed")["points"], 0)
                self.assertEqual(assess(sql, techniques, "needs_review")["points"], 0)

    def test_bonus_is_normalized_and_capped(self):
        def question(score, points, weight=1):
            return dict(weight=weight, score=score, status="passed" if score >= 60 else "needs_review",
                        difficulty={"points": points})
        for n in (1, 3, 20):
            report = project_grading.aggregate([question(92, 2)] * n)
            self.assertEqual((report["baseScore"], report["difficultyBonus"], report["score"]), (92, 2, 94))
        self.assertEqual(project_grading.aggregate([question(99, 5)])["score"], 100)
        report = project_grading.aggregate([question(90, 5), question(59, 5), question(91, 2)])
        self.assertEqual((report["score"], report["difficultyBonus"], report["pending"]), (82.33, 2.33, 1))
        self.assertEqual(report["questions"][1]["score"], 59)
        self.assertEqual(project_grading.aggregate([question(90, 5, 3), question(70, 0)])["score"], 88.75)

    def test_empty_setup(self):
        self.assertEqual(missing_initial_table(["CREATE VIEW v AS SELECT * FROM grades"]), "grades")
        self.assertIsNone(missing_initial_table(["CREATE TABLE grades(id INT)", "SELECT * FROM grades"]))
        self.assertIsNone(missing_initial_table(["SELECT 1", "WITH t AS (SELECT 2) SELECT * FROM t"]))
        self.assertIsNone(missing_initial_table(["CREATE VIEW v AS SELECT 1 AS id", "SELECT * FROM v"]))

    def test_parser(self):
        with self.assertRaisesRegex(ValueError, "仅支持综合实践报告"):
            parse_project(document(), "综合实践报告.docx")
        p = parse_legacy_project(document(), "one.docx")
        self.assertEqual(p["title"], "成绩查询系统")
        self.assertIn("INSERT INTO", p["setupSql"])
        self.assertEqual(len(p["questions"]), 2)
        self.assertIn("id\nFROM", p["questions"][0]["sql"])
        with self.assertRaises(ValueError):
            parse_project(b"invalid", "test.docx")

    def test_project_statements(self):
        views = {}
        project_statements("CREATE VIEW v AS SELECT id FROM grades;", views)
        self.assertIn("FROM grades", project_statements("SELECT * FROM v", views)[0])
        self.assertEqual(project_statements("START TRANSACTION; SELECT 1; ROLLBACK", {})[-1], "ROLLBACK")
        for sql in ["BEGIN; SELECT 1", "BEGIN; CREATE TABLE t(id int); ROLLBACK", "USE other_db", "DROP TABLE grades"]:
            with self.assertRaises(ValueError):
                project_statements(sql, {})
        with self.assertRaises(ValueError):
            parse_statements("START TRANSACTION; SELECT 1; ROLLBACK")

    def test_grading_is_per_question(self):
        def judge(schema, system, content, **kwargs):
            if schema is flow.SqlAudit:
                return {"has_error": False, "issues": []}
            if schema in (flow.RequirementAudit, flow.ProjectRequirementAudit):
                ok = "返回编号 2" not in content
                return {"checks": [{"met": ok, "criterion": "编号", "evidence": "第 1 行", "fix": "修改筛选条件"}],
                        "techniques": ["分组聚合"] if schema is flow.ProjectRequirementAudit else [],
                        "matches": ok, "quality": 10, "quality_issues": []}
            return {"verdict": "matched", "report": "结果一致"}

        graph = flow.build_graph(judge=judge, executor=lambda *_: self.fail("不应重复执行"))
        parts = parse_legacy_project(document(), "one.docx")["questions"]
        snapshot = {"weights": Weights().model_dump(), "pass": 60, "models": ["test", "test"]}
        execution = {"result_preview": {"columns": ["id"], "rows": [[1]]}, "rollback": False}
        with patch.object(flow, "_grading_graph", return_value=graph), patch.object(flow, "is_configured", return_value=True):
            normal = flow.run("SELECT 2", "返回编号 2", None, "test")
            self.assertEqual(normal["status"], "failed_requirement")
            parts[0]["images"] = ["data:image/png;base64,AA=="]
            result = [project_grading.grade_part(p, execution, "grades", snapshot, None) for p in parts]
            self.assertEqual([r["score"] for r in result], [100, 30])
            self.assertEqual(result[1]["status"], "needs_review")
            result.append(result[0])
            total = project_grading.aggregate(result)
            self.assertEqual((total["score"], total["pending"]), (76.67, 1))
            self.assertNotIn("difficultyBonus", total)
            snapshot["difficultyVersion"] = 1
            parts[0]["sql"] = "SELECT id, COUNT(*) FROM grades GROUP BY id"
            graded = project_grading.grade_part(parts[0], execution, "grades", snapshot, None)
            self.assertEqual(graded["difficulty"]["points"], 2)
            parts[0]["images"] = []
            unverified = project_grading.grade_part(parts[0], execution, "grades", snapshot, None)
            self.assertEqual((unverified["score"], unverified["status"]), (59, "needs_review"))
            self.assertEqual(unverified["difficulty"]["points"], 0)

    def test_publish_to_multiple_classes_atomically(self):
        conn = engine.connect()
        self.addCleanup(conn.close)
        self.addCleanup(conn.begin().rollback)
        factory = sessionmaker(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)

        def test_db():
            with factory() as db:
                yield db

        app.dependency_overrides[get_db] = test_db
        self.addCleanup(app.dependency_overrides.pop, get_db)
        with factory.begin() as db:
            teacher = User(account=uuid4().hex, name="实践教师", role="teacher", password_hash="unused")
            db.add(teacher)
            db.flush()
            first, second, third = [ClassRoom(name=uuid4().hex, teacher_id=teacher.id) for _ in range(3)]
            other = ClassRoom(name=uuid4().hex)
            db.add_all([first, second, third, other])

        client = TestClient(app, headers={"Authorization": "Bearer " + create_token(teacher.id, "teacher")})
        self.addCleanup(client.close)
        url = "/api/v1/project-periods"
        now = datetime.now()
        form = dict(name="数据库综合实践", classId=first.id, attempts=1,
                    start=now.isoformat(), deadline=(now + timedelta(days=7)).isoformat())
        template = practice_document(blank=True)
        denied = client.post(url, data={**form, "extraClassIds": [second.id, other.id]})
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(client.get(url).json(), [])
        result = client.post(url, data={**form, "extraClassIds": [first.id, second.id, second.id]},
                             files={"template": ("template.docx", template)})
        self.assertEqual(result.status_code, 200, result.text)
        rows = client.get(url).json()
        self.assertEqual(len(rows), 2)
        self.assertEqual({row["classId"] for row in rows}, {first.id, second.id})
        self.assertEqual(next(row["id"] for row in rows if row["classId"] == first.id), result.json()["id"])
        for row in rows:
            self.assertEqual(row["attempts"], 1)
            self.assertEqual(client.get(url + "/" + row["id"] + "/template").content, template)
        duplicate = client.post(url, data={**form, "classId": third.id, "extraClassIds": [first.id]})
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(client.get(url).json(), rows)

    @patch.object(flow, "is_configured", return_value=True)
    def test_submit_worker_and_latest_access(self, configured):
        conn = engine.connect()
        transaction = conn.begin()
        factory = sessionmaker(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
        def test_db():
            with factory() as session:
                yield session
        app.dependency_overrides[get_db] = test_db
        self.addCleanup(conn.close)
        self.addCleanup(transaction.rollback)
        self.addCleanup(app.dependency_overrides.pop, get_db)
        def headers(user):
            return {"Authorization": "Bearer " + create_token(user.id, user.role)}
        with factory.begin() as db:
            owner = User(account=uuid4().hex, name="项目教师", role="teacher", password_hash="unused")
            db.add(owner)
            db.flush()
            teacher = headers(owner)
            students = [User(account=uuid4().hex, name="项目测试", student_no=uuid4().hex[:8],
                             password_hash="unused") for _ in range(2)]
            room = ClassRoom(name=uuid4().hex, teacher_id=owner.id)
            db.add(room)
            db.flush()
            outsider = User(account=uuid4().hex, name="其他老师", role="teacher", password_hash="unused")
            for u in students:
                u.class_id = room.id
            db.add_all([outsider, *students])
            db.flush()
            student, other = map(headers, students)
            unauthorized = headers(outsider)
        client = TestClient(app)
        self.addCleanup(client.close)
        path = "/api/v1/projects"
        files = {"file": ("sample.docx", practice_document())}
        template = ("template.docx", practice_document(blank=True))
        legacy = {"file": ("综合实践报告.docx", document())}
        data = {"title": "自拟选题", "requestId": uuid4().hex, "setup": "CREATE TABLE grades(id INT)"}
        self.assertEqual(client.post(path + "/preview", files=files, headers=teacher).status_code, 403)
        self.assertEqual(client.post(path + "/preview", files=legacy, headers=student).status_code, 422)
        self.assertEqual(len(client.post(path + "/preview", files=files, headers=student).json()["questions"]), 2)
        self.assertEqual(client.get(path, headers=student).json(), [])
        periods = "/api/v1/project-periods"
        now = datetime.now()
        form = dict(name="学期一", classId=room.id, attempts=2,
                    start=(now-timedelta(days=1)).isoformat(), deadline=(now+timedelta(days=2)).isoformat())
        self.assertEqual(client.post(periods, data=form, headers=unauthorized).status_code, 403)
        self.assertEqual(client.post(periods, data={**form, "format": "split"}, headers=teacher).status_code, 422)
        self.assertEqual(client.post(periods, data=form, files={"template": legacy["file"]}, headers=teacher).status_code, 422)
        result = client.post(periods, data=form, files={"template": template}, headers=teacher)
        self.assertEqual(result.status_code, 200, result.text)
        key = data["periodId"] = result.json()["id"]
        base = periods + "/" + key
        with factory.begin() as db:
            old = ProjectPeriod(name="旧批次", class_id=room.id, start=now-timedelta(hours=1),
                                deadline=now+timedelta(days=1), format="split", attempts=2)
            db.add(old)
        self.assertEqual(client.post(path + "/preview", files=legacy, headers=student).status_code, 422)
        self.assertEqual(client.post(path, data=data, files=legacy, headers=student).status_code, 422)
        self.assertEqual(client.post(path, data={**data, "periodId": old.id}, files=files, headers=student).status_code, 422)
        student_period, = client.get(periods, headers=student).json()
        self.assertEqual(student_period["format"], "practice")
        self.assertNotIn(old.id, [p["id"] for p in client.get(periods, headers=teacher).json()])
        self.assertTrue(student_period["hasTemplate"])
        self.assertNotIn("submittedCount", student_period)
        self.assertNotIn("studentCount", student_period)
        self.assertEqual(client.get(periods, headers=unauthorized).json(), [])

        def teacher_period():
            return next(p for p in client.get(periods, headers=teacher).json() if p["id"] == data["periodId"])

        published = teacher_period()
        self.assertEqual((published["name"], published["classId"], published["phase"]),
                         ("学期一", room.id, "open"))
        self.assertEqual((published["studentCount"], published["submittedCount"]), (2, 0))
        self.assertEqual(client.get(base+"/template", headers=student).content, template[1])
        self.assertEqual(client.get(base+"/roster", headers=unauthorized).status_code, 403)
        self.assertEqual(len(client.get(base+"/roster", headers=teacher).json()), 2)
        extension = (now+timedelta(days=5)).replace(microsecond=0).isoformat()
        self.assertEqual(client.put(base+"/extensions/"+students[0].id, headers=teacher,
                                    json={"deadline": extension}).status_code, 200)
        self.assertEqual(client.get(periods, headers=student).json()[0]["deadline"], extension)
        self.assertNotEqual(client.get(periods, headers=other).json()[0]["deadline"], extension)
        self.assertEqual(client.post(path, headers=student, files=files,
                                     data={**data, "periodId": ""}).status_code, 422)
        def submit():
            return client.post(path, headers=student, files=files, data=data)
        empty = client.post(path, headers=student, files=files, data={**data, "setup": " "})
        self.assertEqual(empty.status_code, 422)
        self.assertIn("grades", empty.json()["detail"])
        self.assertEqual(client.get(path, headers=student).json(), [])
        first = submit()
        self.assertEqual(first.status_code, 200, first.text)
        key = first.json()["id"]
        original = f"{path}/{key}/download"
        self.assertEqual(client.get(original).status_code, 401)
        for headers_for_student in (student, other):
            self.assertEqual(client.get(original, headers=headers_for_student).status_code, 403)
        self.assertEqual(client.get(f"{path}/{uuid4().hex}/download", headers=teacher).status_code, 404)
        queued = client.get(original, headers=teacher)
        self.assertEqual(queued.status_code, 200)
        self.assertEqual(queued.content, files["file"][1])
        self.assertIn("wordprocessingml.document", queued.headers["content-type"])
        self.assertIn("attachment", queued.headers["content-disposition"])
        self.assertIn("no-store", queued.headers["cache-control"])
        self.assertEqual(submit().json()["id"], key)
        data["requestId"] = uuid4().hex
        self.assertEqual(submit().status_code, 409)
        with factory.begin() as db:
            job = db.get(Project, key)
            job.status, job.owner = "running", "test"
        result = {"status": "passed", "score": 92, "stages": [], "outputs": {}}
        run = {"schema": [], "prefix": "p_test_", "results": [
            {"result_preview": {"columns": ["id"], "rows": [[1]]}} for _ in range(2)]}
        def full_goal(index, *_):
            title, rubric = criteria.GOALS[index]
            items = [dict(name=name, maximum=n, score=n, comment="通过") for name, n in rubric]
            total = sum(n for _, n in rubric)
            return dict(title=title, items=items, weight=total, score=total, review=False)
        with patch.object(project_grading, "SessionLocal", factory), patch.object(flow, "_executor", return_value=run), \
                patch.object(criteria, "grade_goal", side_effect=full_goal), \
                patch.object(flow, "run", return_value=result):
            project_grading.process(key, "test")
        detail = path + "/" + key
        self.assertEqual(client.get(detail, headers=other).status_code, 404)
        self.assertEqual(client.get(detail, headers=student).status_code, 403)
        pending = client.get(path, headers=student).json()[0]
        self.assertEqual((pending["score"], pending["status"], pending["published"]), (None, "needs_review", False))
        public = client.get(detail, headers=teacher)
        self.assertEqual(public.json()["score"], 85)
        self.assertEqual(public.json()["maxScore"], 85)
        self.assertEqual(public.json()["questions"][0]["score"], 92)
        self.assertIsNone(public.json()["difficultyBonus"])
        self.assertIsNone(public.json()["questions"][0]["difficulty"])
        self.assertNotIn("grades", public.text)
        self.assertNotIn("p_test_", public.text)
        self.assertEqual(client.get(original, headers=teacher).content, files["file"][1])
        self.assertEqual(client.get(original, headers=unauthorized).status_code, 403)
        self.assertEqual(client.get(path, headers=unauthorized).json(), [])
        scores = [item["score"] for ch in public.json()["chapters"] for item in ch["items"]]
        scores[0] -= 1
        adjustment = dict(revision=0, scores=scores, comment="核对原件后扣 1 分")
        self.assertEqual(client.post(detail+"/review", headers=unauthorized, json=adjustment).status_code, 403)
        self.assertEqual(client.post(detail+"/review", headers=teacher, json=adjustment).status_code, 200)
        released = client.get(detail, headers=student).json()
        self.assertEqual((released["prefix"], released["score"]), ("p_test_", 84))
        self.assertEqual(client.get(path, headers=student).json()[0]["score"], 84)
        export = ExportJob(scope="class", ids_json=[room.id])
        with factory() as db:
            grades = combined_grades(db, export, students[0], [])
            self.assertEqual(len(grades), 2)
            self.assertEqual(grades[1][7:10], ["已发布", 84, 85])
            self.assertEqual(len(combined_grades(db, export, outsider, [])), 1)
        new = submit().json()["id"]
        with factory() as db:
            grades = combined_grades(db, export, students[0], [])
            self.assertEqual(grades[1][6:9], [2, "未发布", ""])
        self.assertEqual(client.post(detail+"/review", headers=teacher, json=adjustment).status_code, 409)
        self.assertEqual(submit().json()["id"], new)
        self.assertEqual(teacher_period()["submittedCount"], 1)
        with factory.begin() as db:
            db.get(Project, new).status = "error"
        data.update(requestId=uuid4().hex, title="更换标题仍计入累计上限")
        third = submit()
        self.assertEqual(third.status_code, 409)
        self.assertIn("最多提交 2 次", third.json()["detail"])
        self.assertEqual(client.post(f"{path}/{new}/retry", headers=student).status_code, 200)
        self.assertEqual(client.post(path + "/preview", files=files, headers=student).status_code, 200)
        self.assertEqual(client.post(path, headers=other, files=files, data=data).status_code, 200)
        self.assertEqual(teacher_period()["submittedCount"], 2)
        self.assertEqual(client.get(path, headers=student).json()[0]["submissionLimit"], 2)
        self.assertEqual(client.get(original, headers=teacher).status_code, 409)
        self.assertEqual(client.get(f"{path}/{new}/download", headers=teacher).content, files["file"][1])
        self.assertEqual(client.get(detail, headers=teacher).status_code, 409)
        self.assertEqual(client.get(detail, headers=student).status_code, 200)
        self.assertEqual(len(client.get(path, headers=student).json()), 2)
        visible = [row for row in client.get(path, headers=teacher).json() if row["id"] in (new, key)]
        self.assertEqual([(r["id"], r["submissionCount"]) for r in visible], [(new, 2)])
