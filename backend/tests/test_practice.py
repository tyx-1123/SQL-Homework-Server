import json
import unittest
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.database import get_db, engine
from app.main import app
from app.models import ClassRoom, Project, User, ProjectPeriod
from datetime import datetime, timedelta
from app.security import create_token
from app.services import langgraph_flow as flow, practice_grading as grading, project_grading as pg
from app.services import practice_criteria as criteria, project_rubric, rubric_import
from app.services.exporter import combined_grades
from app.models import ExportJob
from app.services.project_document import parse_project
from app.services.practice_document import heading
from executor.real_backend import project_statements, parse_statements


def report(empty=False):
    doc = Document()
    def paragraphs(*lines):
        for line in lines:
            doc.add_paragraph(line)
    paragraphs("数据库设计  综合实践报告", "项目名称：图书", "1.数据建模", "1.1任务分工")
    for cell, value in zip(doc.add_table(rows=1, cols=4).rows[0].cells, ("1", "查询", "SQL", "负责人甲")):
        cell.text = value
    paragraphs("2.建立数据库和关系表", "2.1创建数据库", "CREATE DATABASE demo;", "2.2创建关系表",
               "2.2.1创建基础表", "CREATE TABLE books(id INT);", "2.3创建触发器", "CREATE TRIGGER test",
               "3.数据插入", "3.1图书", "INSERT INTO books VALUES (1);", "4.数据查询与统计")
    for n, sql in enumerate(["SELECT id FROM books;", "CALL query_books();", ""], 1):
        paragraphs(f"4.{n} 任务{n}", f"4.{n}.1任务描述")
        paragraphs("查询编号" if sql and not empty else "（包括任务目标的具体描述。）", f"4.{n}.2任务实现")
        paragraphs(sql if not empty else "（包括SQL指令以及运行结果）")
    paragraphs("5.权限设计", "5.1角色和权限设计")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "读者查询"
    paragraphs("5.3创建用户账户", "CREATE USER 'demo_user' IDENTIFIED BY 'fixture_only';",
               "5.4测试", "1.使用普通用户查询", "6.总结与反思", "总结内容")
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


class PracticeTests(unittest.TestCase):
    def test_parse_chapters_and_exclude_sensitive_material(self):
        parsed = parse_project(report(), "practice.docx")
        self.assertEqual(len(parsed["chapters"]), 6)
        self.assertTrue(all("weight" not in ch for ch in parsed["chapters"]))
        self.assertEqual(parsed["setupSql"], "CREATE TABLE books(id INT);\nINSERT INTO books VALUES (1);")
        self.assertEqual([q["documentOnly"] for q in parsed["questions"]], [False, True])
        self.assertEqual(parsed["_blocks"]["5.4"], ["1.使用普通用户查询"])
        self.assertNotIn("负责人甲", str(parsed))
        evidence = str(grading.chapter_evidence(parsed, 5))
        self.assertIn("读者查询", evidence)
        self.assertNotIn("demo_user", evidence)
        self.assertNotIn("fixture_only", evidence)
        self.assertIsNone(heading("4.5,"))
        with self.assertRaisesRegex(ValueError, "空白模板"):
            parse_project(report(empty=True), "blank.docx")

    def test_procedure_names_and_insert_id(self):
        advice = grading.procedure_context("DECLARE user_id INT; DECLARE uname INT; SELECT UserID, Uname FROM t;")
        self.assertIn("UserID 和局部变量 user_id 不同名", advice)
        self.assertIn("Uname 和局部变量 uname 同名", advice)
        remember = "SET @last_id = LAST_INSERT_ID()"
        self.assertIn(remember, project_statements(f"BEGIN; {remember}; COMMIT;", {}))
        with self.assertRaises(ValueError):
            parse_statements(remember)
        with self.assertRaises(ValueError):
            project_statements(remember, {})

    def test_missing_chapter_and_weighted_total(self):
        spec = parse_project(report(), "p.docx")
        snapshot = {"chapters": spec["chapters"], "pass": 60}
        for chapter, weight in zip(spec["chapters"], [15, 20, 10, 40, 10, 5]):
            chapter["weight"] = weight  # Preserved snapshot of an old submission.
        spec["chapters"][0]["lines"] = 0
        missing = grading.grade_chapter(spec, 1, snapshot, {})
        self.assertEqual((missing["score"], missing["review"], missing["modelCalls"]), (0, True, 0))
        qs = [dict(weight=1, score=score, status=status, difficulty={"points": 5})
              for score, status in [(100, "passed"), (50, "needs_review")]]
        result = grading.combine(pg.aggregate(qs), [missing, *[dict(score=x) for x in (20, 10, 10, 5)]], snapshot)
        self.assertEqual((result["score"], result["pending"], result["baseScore"]), (77.5, 1, 75))
        self.assertTrue(result["chapters"][3]["review"])

    def test_criteria_and_format(self):
        self.assertEqual(criteria.MAX_SCORE, 85)
        self.assertEqual([sum(n for _, n in rubric) for _, rubric in criteria.GOALS], [40, 35, 5, 5])
        doc = parse_project(report(), "test.docx")
        self.assertEqual(criteria.format_mark(doc)["score"], 4)
        for q in doc["questions"]:
            q["images"] = ["sample"]
        self.assertEqual(criteria.format_mark(doc)["score"], 5)
        doc["_blocks"]["6"] = []
        self.assertEqual(criteria.format_mark(doc)["score"], 5)
        doc["_headings"].append("4.1")
        doc["_placeholders"] = 1
        self.assertEqual(criteria.format_mark(doc)["score"], 3)
        self.assertEqual(criteria.coverage("SELECT 'CREATE VIEW', 'CURSOR'; -- JOIN"), set())
        self.assertEqual(criteria.coverage("SELECT id FROM t ORDER BY id, name;"), set())
        self.assertEqual(criteria.coverage("SELECT a.id, COUNT(*) FROM a JOIN b ON a.id=b.id GROUP BY a.id"), {0, 1})

    def test_exact_maximum_and_missing_techniques(self):
        doc = parse_project(report(), "test.docx")
        doc["questions"][0]["sql"] = "CREATE VIEW v AS SELECT a.id, COUNT(*) FROM a JOIN b ON a.id=b.id GROUP BY a.id;"
        doc["questions"][1]["sql"] = "CREATE PROCEDURE p() BEGIN DECLARE c CURSOR FOR SELECT 1; START TRANSACTION; COMMIT; END;"
        for q in doc["questions"]:
            q["images"] = ["sample"]
        doc["_pictures"]["1.3"] = ["sample"]
        run = {"schema": [], "results": [{}, {"documentOnly": True}]}
        qs = [dict(title="测试", score=100, status="passed", notes=[], stages=[], difficulty={"points": 5})] * 2
        def full(schema, system, content, **opts):
            marks = [{"score": n, "comment": "通过"} for _, n in json.loads(content)["评分项及满分"]]
            return {"marks": marks}
        with patch.object(flow, "_judge", side_effect=full), patch.object(grading, "read_image", return_value="图书"):
            goals = [criteria.grade_goal(i, doc, {"pass": 60, "models": []}, run, qs, []) for i in range(4)]
        data = criteria.combine(goals, qs)
        self.assertEqual(data["score"], 85)
        self.assertNotIn("difficultyBonus", data)
        goals[0]["items"][0]["score"] = 11
        with self.assertRaises(flow.FlowError):
            criteria.combine(goals, qs)
        doc["_blocks"].pop("2.3")
        for q in doc["questions"]:
            q["sql"] = "SELECT 1"
        with patch.object(flow, "_judge") as judge:
            goal = criteria.grade_goal(1, doc, {"pass": 60}, run, qs, [])
            self.assertEqual(goal["score"], 0)
            judge.assert_not_called()

    def test_extract_rubric_formats(self):
        from openpyxl import Workbook
        doc = Document()
        doc.add_paragraph("评分标准（总分100分）")
        table = doc.add_table(rows=0, cols=3)
        for values in [("评分项", "评分细则", "分值"), ("SQL 设计", "说明索引依据", "30分"),
                       ("数据质量", "字段完整", "70"), ("合计", "", "100")]:
            for cell, value in zip(table.add_row().cells, values):
                cell.text = value
        stream = BytesIO()
        doc.save(stream)
        target = [{"name": "SQL 设计", "maximum": 30, "description": "说明索引依据"},
                  {"name": "数据质量", "maximum": 70, "description": "字段完整"}]
        book = Workbook()
        book.active.append(["评分项", "权重", "说明"])
        book.active.append(["SQL 设计", 0.3, "说明索引依据"])
        book.active["B2"].number_format = "0%"
        book.active.append(["数据质量", "70%", "字段完整"])
        excel = BytesIO()
        book.save(excel)
        samples = {
            "评分表.docx": stream.getvalue(),
            "规则.xlsx": excel.getvalue(),
            "规则.txt": "评分标准（总分100分）\n1. SQL 设计（30分）：说明索引依据\n2. 数据质量 70分，字段完整\n合计100分".encode(),
            "规则.csv": "评分项,分值,说明\nSQL 设计,30,说明索引依据\n数据质量,70,字段完整".encode("gb18030"),
            "规则.md": "|评分项|分值|说明|\n|---|---|---|\n|SQL 设计|30|说明索引依据|\n|数据质量|70|字段完整|".encode(),
        }
        for filename, data in samples.items():
            with self.subTest(filename=filename):
                self.assertEqual(rubric_import.extract(filename, data)["items"], target)
        for filename, data in [("空.pdf", b"broken"), ("规则.txt", "不含分值".encode()), ("规则.exe", b"abc")]:
            with self.assertRaises(ValueError):
                rubric_import.extract(filename, data)

    def test_weighted_builtin_and_teacher_rules(self):
        items = project_rubric.default_items()
        rules = {"items": [{**items[2], "maximum": 30}, {**items[6], "maximum": 20},
                           {**items[-1], "maximum": 10},
                           {"name": "数据一致性", "maximum": 40, "description": "检查插入顺序"}]}
        snap = {**project_rubric.snapshot(rules), "pass": 60, "models": []}
        doc = parse_project(report(), "test.docx")
        execution = {"schema": [], "results": [{}, {"documentOnly": True}]}
        questions = [dict(title="测试", score=100, status="passed", notes=[], stages=[])] * 2

        def judge(schema, system, content, **kwargs):
            data = json.loads(content)
            self.assertNotIn("fixture_only", content)
            if data["目标"] == "教师自定义评分项":
                self.assertEqual(data["教师评分细则"], {"数据一致性": "检查插入顺序"})
            return {"marks": [dict(score=n, comment="已核实") for _, n in data["评分项及满分"]]}

        with patch.object(flow, "_judge", side_effect=judge) as calls:
            goals = [criteria.grade_goal(i, doc, snap, execution, questions, []) for i in range(4)]
        self.assertEqual(calls.call_count, 2)
        self.assertEqual([goal["score"] for goal in goals], [29, 0, 8, 40])
        result = criteria.combine(goals, questions, rules)
        self.assertEqual((result["maxScore"], result["score"]), (100, 77))
        with self.assertRaises(flow.FlowError):
            criteria.combine(goals, questions)

    @patch.object(flow, "is_configured", return_value=True)
    def test_custom_rubric_lifecycle(self, _):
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
            teacher, outsider, student = [User(account=uuid4().hex, role=role, name=role, password_hash="unused")
                                          for role in ("teacher", "teacher", "student")]
            db.add_all([teacher, outsider, student])
            db.flush()
            room = ClassRoom(name=uuid4().hex, teacher_id=teacher.id)
            db.add(room)
            db.flush()
            student.class_id = room.id

        def auth(u):
            return {"Authorization": "Bearer " + create_token(u.id, u.role)}

        client = TestClient(app, headers=auth(teacher))
        self.addCleanup(client.close)
        url = "/api/v1/project-periods"
        files = {"file": ("rules.txt", "SQL设计 50分 需完整可运行\n数据质量 50分 说明数据来源".encode())}
        self.assertEqual(client.post(url + "/rubric/extract", files=files, headers=auth(student)).status_code, 403)
        defaults = client.get(url + "/rubric/default").json()
        self.assertEqual(project_rubric.maximum(defaults), 85)
        extracted = client.post(url + "/rubric/extract", files=files)
        self.assertEqual(extracted.status_code, 200, extracted.text)
        rules = {"items": extracted.json()["items"]}
        now = datetime.now()
        form = dict(name="新评分标准", classId=room.id, attempts=2, start=(now-timedelta(days=1)).isoformat(),
                    deadline=(now+timedelta(days=1)).isoformat(), rubric=json.dumps(rules))
        for bad in [[], rules["items"] * 2, [dict(name="测试", maximum=-1)], [dict(name=" ", maximum=1)]]:
            response = client.post(url, data={**form, "rubric": json.dumps({"items": bad})})
            self.assertEqual(response.status_code, 422)
        res = client.post(url, data=form)
        self.assertEqual(res.status_code, 200, res.text)
        period_id = res.json()["id"]
        period, = client.get(url, headers=auth(student)).json()
        self.assertEqual((period["maxScore"], period["rubric"]), (100, rules))
        files = {"file": ("practice.docx", report())}
        projects = "/api/v1/projects"
        preview = client.post(projects + "/preview", data={"periodId": period_id}, files=files, headers=auth(student))
        self.assertEqual(preview.json()["maxScore"], 100)
        submission = client.post(projects, data={"title": "新评分", "periodId": period_id, "requestId": uuid4().hex},
                                 files=files, headers=auth(student))
        key = submission.json()["id"]
        update = url + "/" + period_id + "/rubric"
        for user in (student, outsider):
            self.assertEqual(client.put(update, headers=auth(user), json={"rubric": None}).status_code, 403)
        self.assertEqual(client.put(update, json={"rubric": None}).json()["maxScore"], 85)
        with factory.begin() as db:
            job = db.get(Project, key)
            self.assertEqual(job.snapshot["rubric"], rules)
            self.assertEqual(job.snapshot["maxScore"], 100)
            job.status, job.owner = "running", "test"
            job.report = {"execution": {"prefix": "demo_", "schema": [], "results": [{}, {}]},
                          "questions": [dict(title="测试", score=100, status="passed", notes=[], stages=[])] * 2}
        with patch.object(pg, "SessionLocal", factory), patch.object(flow, "_judge", return_value={
                "marks": [dict(score=40, comment="良好"), dict(score=45, comment="良好")]}):
            pg.process(key, "test")
        detail = projects + "/" + key
        self.assertEqual(client.get(detail, headers=auth(student)).status_code, 403)
        self.assertEqual(client.post(detail + "/review", json={"scores": [40, 45], "revision": 0}).status_code, 200)
        result = client.get(detail, headers=auth(student)).json()
        self.assertEqual((result["score"], result["maxScore"], result["rubric"]), (85, 100, rules))
        doc = Document(BytesIO(client.get(detail + "/report.docx").content))
        self.assertIn("85 / 100", doc.element.xml)
        self.assertIn("需完整可运行", doc.element.xml)
        with factory() as db:
            self.assertEqual(combined_grades(db, ExportJob(scope="term"), student, [])[1][8:10], [85, 100])

    @patch.object(flow, "is_configured", return_value=True)
    def test_submit_resume_report(self, _):
        conn = engine.connect()
        tx = conn.begin()
        factory = sessionmaker(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
        def test_db():
            with factory() as db:
                yield db
        self.addCleanup(conn.close)
        self.addCleanup(tx.rollback)
        app.dependency_overrides[get_db] = test_db
        self.addCleanup(app.dependency_overrides.pop, get_db)
        with factory.begin() as db:
            student = User(account=uuid4().hex, name="综合实践测试", student_no=uuid4().hex[:8],
                           password_hash="unused")
            teacher = User(account=uuid4().hex, name="实践教师", role="teacher", password_hash="unused")
            db.add(teacher)
            db.flush()
            room = ClassRoom(name=uuid4().hex, teacher_id=teacher.id)
            db.add(room)
            db.flush()
            student.class_id = room.id
            period = ProjectPeriod(class_id=room.id, name="学期一", attempts=2, format="practice",
                                   start=datetime.now()-timedelta(days=1), deadline=datetime.now()+timedelta(days=1))
            db.add_all([student, period])
            db.flush()
            auth = {"Authorization": "Bearer " + create_token(student.id, "student")}
            teacher_headers = {"Authorization": "Bearer " + create_token(teacher.id, "teacher")}
        client = TestClient(app, headers=auth)
        self.addCleanup(client.close)
        url = "/api/v1/projects"
        files = {"file": ("practice.docx", report())}
        preview = client.post(url + "/preview", files=files).json()
        self.assertEqual(len(preview["chapters"]), 6)
        self.assertEqual(preview["maxScore"], 85)
        self.assertNotIn("_blocks", preview)
        self.assertNotIn("_pictures", preview)
        key = client.post(url, data={"requestId": uuid4().hex, "periodId": period.id, "title": "综合测试"}, files=files).json()["id"]
        word = f"{url}/{key}/report.docx"
        self.assertEqual(client.get(word, headers=teacher_headers).status_code, 409)
        self.assertEqual(client.get(word).status_code, 403)
        with factory.begin() as db:
            job = db.get(Project, key)
            job.status, job.owner = "running", "test"
            # Simulate a lease reclaimed after isolated execution.
            job.report = {"execution": {"prefix": "p_test_", "schema": [], "results": [
                {"result_preview": {"columns": ["id"], "rows": [[1]]}}, {"documentOnly": True}]},
                "chapters": []}

        def judge(schema, system, content, **options):
            if schema is grading.ChapterAudit:
                return {"marks": [{"score": n, "comment": "证据完整"} for _, n in json.loads(content)["评分项及满分"]]}
            if schema is flow.SqlAudit:
                return {"has_error": False, "issues": []}
            if schema is flow.RequirementAudit:
                return dict(matches=True, quality=10, checks=[dict(met=True, criterion="编号", evidence="查询")])
            return dict(verdict="matched", report="结果一致")

        graph = flow.build_graph(judge=judge)
        with patch.object(pg, "SessionLocal", factory), patch.object(flow, "_executor") as executor, \
             patch.object(flow, "_grading_graph", return_value=graph), patch.object(flow, "_judge", side_effect=judge) as audit, \
             patch.object(grading, "compare_practice", return_value=dict(verdict="matched", report="结果一致")):
            pg.process(key, "test")
            executor.assert_not_called()
            self.assertEqual(audit.call_count, 3)
        self.assertEqual(client.get(f"{url}/{key}").status_code, 403)
        self.assertIsNone(client.get(url).json()[0]["score"])
        data = client.get(f"{url}/{key}", headers=teacher_headers).json()
        self.assertEqual([q["score"] for q in data["questions"]], [100, 100])
        self.assertEqual(data["diagnosticVersion"], 2)
        self.assertEqual(data["questions"][0]["verification"], "MySQL 执行成功")
        restricted = data["questions"][1]
        self.assertEqual(restricted["status"], "needs_review")
        self.assertNotIn("execution", [stage["stage"] for stage in restricted["stages"]])
        self.assertIn("80/80", str(restricted["notes"]))
        self.assertEqual([ch["score"] for ch in data["chapters"]], [39, 5, 5, 4])
        self.assertNotIn("usage", str(data))
        self.assertEqual((data["score"], data["pending"], data["maxScore"]), (53, 1, 85))
        self.assertIsNone(data["difficultyBonus"])
        self.assertTrue(all(q["difficulty"] is None for q in data["questions"]))
        self.assertEqual(client.get(url).json()[0]["status"], "needs_review")
        with patch.object(flow, "_judge") as audit:
            response = client.get(word, headers=teacher_headers)
            self.assertEqual(response.status_code, 200)
            audit.assert_not_called()
        doc = Document(BytesIO(response.content))
        self.assertIn("53 / 85", " ".join(p.text for p in doc.paragraphs))
        self.assertEqual([len(t.rows)-1 for t in doc.tables], [5, 7, 1, 1, 2])
        self.assertEqual(doc.tables[3].cell(1, 0).text, "报告书是否规范")
        self.assertNotIn("fixture_only", doc.element.xml)
        review = f"{url}/{key}/review"
        scores = [item["score"] for ch in data["chapters"] for item in ch["items"]]
        self.assertEqual(len(scores), 14)
        body = dict(scores=scores, revision=0)
        scores[0] = 11
        self.assertEqual(client.post(review, json=body, headers=teacher_headers).status_code, 422)
        scores[0] = 8
        self.assertEqual(client.post(review, json=body, headers=teacher_headers).status_code, 422)
        body["comment"] = "需求分析未说明业务范围，扣两分"
        self.assertEqual(client.post(review, json=body).status_code, 403)
        self.assertEqual(client.post(review, json=body, headers=teacher_headers).status_code, 200)
        self.assertEqual(client.post(review, json=body, headers=teacher_headers).status_code, 409)
        final = client.get(f"{url}/{key}").json()
        self.assertEqual((final["score"], final["review"]["aiScore"], final["pending"]), (51, 53, 0))
        self.assertEqual(final["chapters"][0]["score"], 37)
        revised = Document(BytesIO(client.get(word, headers=teacher_headers).content))
        self.assertIn("51 / 85", revised.element.xml)
        self.assertIn(body["comment"], revised.element.xml)
        self.assertEqual(revised.tables[-1].cell(2, 2).text, "已复核")
        with factory() as db:
            self.assertEqual(db.get(Project, key).report["score"], 53)
        self.assertEqual(client.post(url, data={"requestId": uuid4().hex, "periodId": period.id, "title": "新版"}, files=files).status_code, 200)
        self.assertEqual(client.get(word, headers=teacher_headers).status_code, 409)
