import csv
import unittest
from datetime import datetime, timedelta
from io import StringIO
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.database import engine, get_db
from app.main import app
from app.models import AttendanceSession, ClassRoom, User
from app.security import create_token


def headers(user):
    return {"Authorization": "Bearer " + create_token(user.id, user.role)}


class ClassroomTests(unittest.TestCase):
    attendance = "/api/v1/attendance"
    resources = "/api/v1/resources"

    def setUp(self):
        conn = engine.connect()
        self.addCleanup(conn.close)
        self.addCleanup(conn.begin().rollback)
        self.factory = sessionmaker(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)

        def test_db():
            with self.factory() as db:
                yield db

        app.dependency_overrides[get_db] = test_db
        self.addCleanup(app.dependency_overrides.pop, get_db)
        with self.factory.begin() as db:
            def user(role, name, room=None):
                row = User(account=uuid4().hex, name=name, role=role, password_hash="unused",
                           student_no=uuid4().hex[:10] if room else None, class_id=room.id if room else None,
                           platform_admin=role == "admin")
                db.add(row)
                db.flush()
                return row

            self.teacher = user("teacher", "陈老师")
            self.other = user("teacher", "其他教师")
            self.admin = user("admin", "管理员")
            self.room = ClassRoom(name="数据库原理 " + uuid4().hex[:5], teacher_id=self.teacher.id)
            self.another = ClassRoom(name=uuid4().hex, teacher_id=self.other.id)
            db.add_all([self.room, self.another])
            db.flush()
            self.student = user("student", "林同学", self.room)
            self.classmate = user("student", "周同学", self.room)
            self.outsider = user("student", "其他班学生", self.another)
        self.client = TestClient(app, headers=headers(self.teacher))
        self.addCleanup(self.client.close)
        self.body = {"classId": self.room.id, "title": "数据库实验", "minutes": 10, "code": "001862"}
        self.answer = {"code": self.body["code"]}

    def start(self):
        result = self.client.post(self.attendance, json=self.body)
        self.assertEqual(result.status_code, 201, result.text)
        return self.attendance + "/" + result.json()["id"]

    def test_attendance_code_required_and_private(self):
        student = headers(self.student)
        missing = {k: v for k, v in self.body.items() if k != "code"}
        self.assertEqual(self.client.post(self.attendance, json=missing).status_code, 422)
        for code in ["", "123", "123456789", "12AB", 1234]:
            self.assertEqual(self.client.post(self.attendance, json={**self.body, "code": code}).status_code, 422)
        path = self.start()
        self.assertEqual(self.client.get(self.attendance).json()[0]["code"], "001862")
        self.assertNotIn("code", self.client.get(self.attendance, headers=student).json()[0])
        self.assertEqual(self.client.post(path + "/sign", headers=student).status_code, 422)
        for code in ["", "1862", "123456"]:
            result = self.client.post(path + "/sign", headers=student, json={"code": code})
            self.assertEqual(result.status_code, 422)
            self.assertNotIn(self.body["code"], result.text)
        self.assertEqual(self.client.get(self.attendance).json()[0]["signed"], 0)
        self.assertEqual(self.client.post(path + "/sign", headers=student, json=self.answer).status_code, 200)
        self.assertNotIn("签到码", self.client.get(path + "/roster.csv").text)
        self.client.post(path + "/close")
        self.assertNotIn("code", self.client.get(self.attendance).json()[0])

    def test_sign_and_close(self):
        path = self.start()
        student = headers(self.student)
        row, = self.client.get(self.attendance, headers=student).json()
        self.assertTrue(row["active"])
        self.assertNotIn("signed", row)
        self.assertIsNone(row["signedAt"])
        signed = self.client.post(path + "/sign", json=self.answer, headers=student).json()
        self.assertTrue(signed["signedAt"])
        self.assertEqual(self.client.post(path + "/sign", json=self.answer, headers=student).json(), signed)
        row, = self.client.get(self.attendance).json()
        self.assertEqual((row["signed"], row["total"]), (1, 2))
        roster = self.client.get(path + "/roster").json()
        self.assertEqual({r["id"]: r["signedAt"] for r in roster},
                         {self.student.id: signed["signedAt"], self.classmate.id: None})
        self.assertEqual(self.client.post(path + "/close").status_code, 204)
        self.assertFalse(self.client.get(self.attendance, headers=student).json()[0]["active"])
        self.assertEqual(self.client.post(path + "/sign", json=self.answer, headers=headers(self.classmate)).status_code, 409)
        data = self.client.get(path + "/roster.csv")
        rows = list(csv.DictReader(StringIO(data.content.decode("utf-8-sig"))))
        self.assertEqual({r["姓名"]: r["签到状态"] for r in rows}, {"林同学": "已签到", "周同学": "未签到"})

    def test_expiry_and_class_changes(self):
        for changes in [{"title": "  "}, {"minutes": 0}, {"minutes": 181}]:
            self.assertEqual(self.client.post(self.attendance, json={**self.body, **changes}).status_code, 422)
        path = self.start()
        with self.factory.begin() as db:
            db.get(User, self.outsider.id).class_id = self.room.id
            db.get(User, self.student.id).class_id = self.another.id
            db.get(AttendanceSession, path.split("/")[-1]).ends_at = datetime.now() - timedelta(seconds=1)
        self.assertEqual(self.client.post(path + "/sign", json=self.answer, headers=headers(self.classmate)).status_code, 409)
        for u in (self.student, self.outsider):
            self.assertEqual(self.client.get(self.attendance, headers=headers(u)).json(), [])
            self.assertEqual(self.client.post(path + "/sign", json=self.answer, headers=headers(u)).status_code, 403)
        roster = self.client.get(path + "/roster").json()
        self.assertEqual({r["id"] for r in roster}, {self.student.id, self.classmate.id})

    def test_attendance_access(self):
        path = self.start()
        for u in (self.other, self.student, self.outsider, self.admin):
            auth = headers(u)
            self.assertEqual(self.client.post(self.attendance, headers=auth, json=self.body).status_code, 403)
            self.assertEqual(self.client.get(path + "/roster", headers=auth).status_code, 403)
            self.assertEqual(self.client.get(path + "/roster.csv", headers=auth).status_code, 403)
            self.assertEqual(self.client.post(path + "/close", headers=auth).status_code, 403)
        for u in (self.teacher, self.other, self.outsider, self.admin):
            self.assertEqual(self.client.post(path + "/sign", json=self.answer, headers=headers(u)).status_code, 403)

    def upload(self, name="教学示例.sql", content=b"SELECT 1;", user=None):
        return self.client.post(self.resources, files={"file": (name, content)},
                                data={"classId": self.room.id, "description": " 查询示例 "},
                                headers=headers(user or self.teacher))

    def test_resource_lifecycle(self):
        result = self.upload()
        self.assertEqual(result.status_code, 201, result.text)
        item = result.json()
        self.assertEqual(item["description"], "查询示例")
        self.assertNotIn("content", item)
        path = self.resources + "/" + item["id"]
        for u in (self.student, self.teacher):
            self.assertEqual(self.client.get(self.resources, headers=headers(u)).json(), [item])
            response = self.client.get(path + "/download", headers=headers(u))
            self.assertEqual(response.content, b"SELECT 1;")
            self.assertIn("attachment", response.headers["Content-Disposition"])
            self.assertIn("no-store", response.headers["Cache-Control"])
        for u in (self.other, self.outsider):
            self.assertEqual(self.client.get(self.resources, headers=headers(u)).json(), [])
        for u in (self.other, self.admin, self.outsider):
            self.assertEqual(self.client.get(path + "/download", headers=headers(u)).status_code, 403)
        for u in (self.other, self.admin, self.student):
            self.assertEqual(self.upload(user=u).status_code, 403)
            self.assertEqual(self.client.delete(path, headers=headers(u)).status_code, 403)
        with self.factory.begin() as db:
            db.get(ClassRoom, self.room.id).teacher_id = self.other.id
        self.assertEqual(self.client.get(path + "/download").status_code, 403)
        self.assertEqual(self.client.delete(path, headers=headers(self.other)).status_code, 204)
        self.assertEqual(self.client.get(path + "/download", headers=headers(self.student)).status_code, 404)

    def test_resource_validation(self):
        for filename in ["../file.pdf", "file.exe", "test.html", "x" * 200 + ".pdf"]:
            self.assertEqual(self.upload(filename).status_code, 422)
        self.assertEqual(self.upload(content=b"").status_code, 422)
        with patch("app.routers.resources.MAX_BYTES", 5):
            self.assertEqual(self.upload().status_code, 413)
            self.assertEqual(self.upload("示例.SQL", b"12345").status_code, 201)
