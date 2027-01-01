import unittest
import uuid
from datetime import datetime, timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.database import engine, get_db
from app.main import app
from app.models import Assignment, ClassInvite, ClassRoom, User, AuditEvent
from app.security import create_token


class UserManagementChecks(unittest.TestCase):
    def setUp(self):
        self.ensure_patcher = patch("app.services.sandbox.ensure_student", return_value="test_student_database")
        self.ensure_patcher.start()
        self.connection = engine.connect()
        self.transaction = self.connection.begin()
        self.db = Session(bind=self.connection, join_transaction_mode="create_savepoint")
        self.admin = self.db.query(User).filter_by(role="admin", platform_admin=True).first()
        self.assertIsNotNone(self.admin, "测试需要已有平台管理员账号")
        self.teacher = User(account=uuid.uuid4().hex, name="测试教师", role="teacher", password_hash="unused")
        self.db.add(self.teacher)
        self.db.flush()
        self.teacher_headers = {"Authorization": f"Bearer {create_token(self.teacher.id, 'teacher')}"}
        self.room = ClassRoom(teacher_id=self.teacher.id, name=f"账户测试-{uuid.uuid4().hex[:8]}")
        self.db.add(self.room)
        self.db.commit()

        def test_db():
            yield self.db

        app.dependency_overrides[get_db] = test_db
        self.client = TestClient(app)
        self.headers = {"Authorization": f"Bearer {create_token(self.admin.id, 'admin')}"}

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.clear()
        self.db.close()
        self.transaction.rollback()
        self.connection.close()
        self.ensure_patcher.stop()

    def test_import_students_csv(self):
        username = "bulk" + uuid.uuid4().hex[:8]
        data = f"账号,姓名,学号,班级,初始密码\n{username},学生,001,{self.room.name},test-only-123"
        response = self.client.post("/api/v1/users/import", headers=self.headers,
                                    files={"file": ("roster.csv", data.encode("utf-8-sig"), "text/csv")})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.db.query(User).filter_by(account=username).one().class_id, self.room.id)

    def test_create_login_update_and_delete(self):
        account = f"student_{uuid.uuid4().hex[:10]}"
        payload = {"account": account, "name": "测试学生", "role": "student",
                   "studentNo": "T100", "classId": self.room.id, "password": "test-password-123"}
        created = self.client.post("/api/v1/users", json=payload, headers=self.headers)
        self.assertEqual(created.status_code, 201, created.text)
        user_id = created.json()["id"]
        self.assertEqual(self.client.get(f"/api/v1/users/{user_id}", headers=self.headers).json()["account"], account)
        self.assertEqual(len(self.client.get("/api/v1/users", params={"keyword": account}, headers=self.headers).json()), 1)
        self.assertEqual(self.client.post("/api/v1/users", json=payload, headers=self.headers).status_code, 409)

        login = self.client.post("/api/v1/auth/login", json={"account": account, "password": payload["password"]})
        self.assertEqual(login.status_code, 200, login.text)
        student_headers = {"Authorization": f"Bearer {login.json()['token']}"}
        self.assertEqual(self.client.get("/api/v1/users", headers=student_headers).status_code, 403)

        updated = self.client.patch(f"/api/v1/users/{user_id}", json={**payload, "name": "新姓名", "password": ""}, headers=self.headers)
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["name"], "新姓名")
        self.assertEqual(self.client.post("/api/v1/auth/login", json={"account": account, "password": payload["password"]}).status_code, 200)

        self.assertEqual(self.client.delete(f"/api/v1/users/{self.admin.id}", headers=self.headers).status_code, 409)
        self.assertEqual(self.client.delete(f"/api/v1/users/{user_id}", headers=self.headers).status_code, 204)
        self.assertEqual(self.client.get(f"/api/v1/users/{user_id}", headers=self.headers).status_code, 404)

    def test_history_prevents_deletion_and_role_change(self):
        account = f"teacher_{uuid.uuid4().hex[:10]}"
        payload = {"account": account, "name": "测试教师", "role": "teacher", "password": "test-password-123"}
        created = self.client.post("/api/v1/users", json=payload, headers=self.headers)
        self.assertEqual(created.status_code, 201, created.text)
        user_id = created.json()["id"]
        self.db.add(Assignment(title="历史作业", requirement="", class_id=self.room.id, created_by=user_id))
        self.db.commit()
        self.assertEqual(self.client.delete(f"/api/v1/users/{user_id}", headers=self.headers).status_code, 409)
        changed = {**payload, "role": "student", "classId": self.room.id, "studentNo": "T101", "password": ""}
        self.assertEqual(self.client.patch(f"/api/v1/users/{user_id}", json=changed, headers=self.headers).status_code, 409)

    def test_student_can_register_and_login_without_admin_access(self):
        account = f"new_{uuid.uuid4().hex[:10]}"
        self.assertEqual(self.client.get("/api/v1/auth/classes").status_code, 404)
        code = self.issue(self.room.id)
        payload = {"account": account, "name": "新学生", "studentNo": "NEW001",
                   "classId": self.room.id, "password": "test-password-123", "role": "admin"}
        self.assertEqual(self.client.post("/api/v1/auth/register", json=payload).status_code, 422)
        payload.pop("classId")
        payload["inviteCode"] = " " + code.lower() + " "
        created = self.client.post("/api/v1/auth/register", json=payload)
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()["user"]["role"], "student")
        self.assertEqual(created.json()["user"]["className"], self.room.name)
        self.assertNotIn("inviteCode", created.text)
        token = created.json()["token"]
        self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/users", headers={"Authorization": f"Bearer {token}"}).status_code, 403)
        self.assertEqual(self.client.post("/api/v1/auth/register", json=payload).status_code, 409)
        self.assertEqual(self.client.post("/api/v1/auth/register", json={**payload, "account": account + "x", "inviteCode": "invalid"}).status_code, 422)

    def test_teacher_registration_requires_platform_approval(self):
        account = f"teacher_{uuid.uuid4().hex[:10]}"
        response = self.client.post("/api/v1/auth/register/teacher", json={
            "account": account, "name": "新教师", "password": "test-password-123"})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertTrue(response.json()["pendingApproval"])
        teacher = self.db.query(User).filter_by(account=account).one()
        self.assertEqual(teacher.role, "teacher")
        self.assertFalse(teacher.teacher_approved)
        self.assertFalse(teacher.platform_admin)
        login = {"account": account, "password": "test-password-123"}
        self.assertEqual(self.client.post("/api/v1/auth/login", json=login).status_code, 403)
        listed = self.client.get("/api/v1/users", params={"role": "teacher"}, headers=self.headers)
        self.assertTrue(any(item["id"] == teacher.id and not item["teacherApproved"] for item in listed.json()))
        approved = self.client.post(f"/api/v1/users/{teacher.id}/approve-teacher", headers=self.headers)
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertTrue(approved.json()["teacherApproved"])
        logged_in = self.client.post("/api/v1/auth/login", json=login)
        self.assertEqual(logged_in.status_code, 200, logged_in.text)
        self.assertEqual(logged_in.json()["user"]["role"], "teacher")
        self.assertFalse(logged_in.json()["user"]["platformAdmin"])
        teacher_headers = {"Authorization": f"Bearer {logged_in.json()['token']}"}
        self.assertEqual(self.client.get("/api/v1/users", headers=teacher_headers).status_code, 403)
        self.assertEqual(self.client.post("/api/v1/classes", json={"name": f"教师班级-{uuid.uuid4().hex[:8]}"},
                                          headers=teacher_headers).status_code, 201)

    def test_platform_and_teaching_permissions_are_separate(self):
        room = self.room.id
        for path in ("assignments", "submissions", "projects", "project-periods", "exports",
                     "stats/dashboard", "stats/topics", "classes", f"classes/{room}/students",
                     "grading/tasks/test", "projects/test/download", "exports/test/download"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get("/api/v1/" + path, headers=self.headers).status_code, 403)
        for method, path, body in (
            ("POST", "classes", {"name": "管理员班级"}),
            ("POST", f"classes/{room}/invite", None),
            ("POST", "assignments", {"classId": room, "title": "测试"}),
            ("PATCH", "submissions/test/review", {"score": 80}),
            ("POST", "exports", {"scope": "term", "format": "xlsx"}),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.request(method, "/api/v1/" + path, headers=self.headers,
                                                     json=body).status_code, 403)
        for path in ("users", "settings", "stats/operations", "classes/management"):
            self.assertEqual(self.client.get("/api/v1/" + path, headers=self.teacher_headers).status_code, 403)
        self.issue(room)
        rooms = self.client.get("/api/v1/classes/management", headers=self.headers).json()
        self.assertEqual(next(item for item in rooms if item["id"] == room),
                         {"id": room, "name": self.room.name, "studentCount": 0, "teacherId": self.teacher.id})
        assign = f"/api/v1/classes/{room}/teacher/"
        self.assertEqual(self.client.put(assign + self.admin.id, headers=self.headers).status_code, 404)
        self.assertEqual(self.client.put(assign + self.teacher.id, headers=self.headers).status_code, 200)
        self.assertEqual(self.client.put(assign + self.teacher.id, headers=self.teacher_headers).status_code, 403)

    def issue(self, room_id, previous=None):
        response = self.client.post(f"/api/v1/classes/{room_id}/invite", headers=self.teacher_headers,
                                    json={"inviteCode": previous} if previous else None)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        code = response.json()["inviteCode"]
        self.assertRegex(code, r"^[A-HJ-NP-Z2-9]{8}$")
        return code

    def test_teacher_create_and_rotate(self):
        path = "/api/v1/classes"
        name = "新班" + uuid.uuid4().hex[:10]
        self.assertEqual(self.client.post(path, json={"name": name}).status_code, 401)
        created = self.client.post(path, headers=self.teacher_headers, json={"name": " " + name + " "})
        self.assertEqual(created.status_code, 201)
        self.assertIsNone(created.json()["inviteCode"])
        self.assertEqual(created.json()["name"], name)
        room = created.json()["id"]
        first = self.issue(room)
        self.assertEqual(first, self.issue(room))
        second = self.issue(room, first)
        self.assertNotEqual(first, second)
        with patch("app.services.class_invites.generate_code", side_effect=[first, second, "ABCDEFGH"]):
            self.assertEqual(self.issue(self.room.id), "ABCDEFGH")
        stale = self.client.post(f"{path}/{room}/invite", headers=self.teacher_headers, json={"inviteCode": first})
        self.assertEqual(stale.status_code, 409)
        listing = self.client.get(path, headers=self.teacher_headers).json()
        self.assertEqual(next(item["inviteCode"] for item in listing if item["id"] == room), second)
        payload = {"account": "new" + uuid.uuid4().hex, "name": "新学生", "studentNo": "123",
                   "inviteCode": first, "password": "test-password-123"}
        self.assertEqual(self.client.post("/api/v1/auth/register", json=payload).status_code, 422)
        self.assertIsNone(self.db.query(User).filter_by(account=payload["account"]).first())
        self.assertEqual(self.client.post(path, headers=self.teacher_headers, json={"name": name}).status_code, 409)

    def test_student_class_options_and_selection(self):
        base = "/api/v1/classes"
        options = base + "/available"
        student = User(account=uuid.uuid4().hex, name="选班测试", password_hash="unused")
        other, expired, closed, unpublished = [ClassRoom(teacher_id=self.teacher.id, name=uuid.uuid4().hex) for _ in range(4)]
        self.db.add_all([student, other, expired, closed, unpublished])
        self.db.flush()
        headers = {"Authorization": f"Bearer {create_token(student.id, 'student')}"}
        code = self.issue(self.room.id)
        other_code = self.issue(other.id)
        expired_code = self.issue(expired.id)
        self.db.get(ClassInvite, expired_code).expires_at = datetime.now() - timedelta(minutes=1)
        self.db.commit()
        closed_code = self.issue(closed.id)
        self.assertEqual(self.client.delete(f"{base}/{closed.id}/invite", headers=self.teacher_headers).status_code, 200)
        self.assertEqual(self.client.get(options).status_code, 401)
        self.assertEqual(self.client.get(options, headers=self.teacher_headers).status_code, 403)
        response = self.client.get(options, headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertTrue(all(set(room) == {"id", "name"} for room in response.json()))
        rooms = {room["id"]: room["name"] for room in response.json()}
        self.assertEqual(rooms[self.room.id], self.room.name)
        self.assertEqual(rooms[other.id], other.name)
        self.assertTrue({expired.id, closed.id, unpublished.id}.isdisjoint(rooms))

        def choose(room, invite):
            return self.client.post(base + "/join", headers=headers,
                                    json={"classId": room.id, "inviteCode": invite})
        self.assertEqual(choose(self.room, other_code).status_code, 422)
        self.assertEqual(choose(expired, expired_code).status_code, 422)
        self.assertEqual(choose(closed, closed_code).status_code, 422)
        self.assertIsNone(self.client.get("/api/v1/auth/me", headers=headers).json()["classId"])
        self.assertEqual(choose(self.room, code.lower()).json()["classId"], self.room.id)
        self.assertEqual(self.client.get(options, headers=headers).json(), [])
        self.assertEqual(choose(other, other_code).status_code, 409)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers=headers).json()["classId"], self.room.id)

    def test_join_enrolls_once_and_limits_student_to_their_class(self):
        base = "/api/v1/classes"
        code = self.issue(self.room.id)
        other = ClassRoom(teacher_id=self.teacher.id, name="其他" + uuid.uuid4().hex)
        self.db.add(other)
        self.db.flush()
        other_code = self.issue(other.id)
        for room in [self.room, other]:
            self.db.add(Assignment(title=room.name, class_id=room.id, created_by=self.teacher.id))
        self.db.commit()
        created = self.client.post("/api/v1/users", headers=self.headers, json={
            "account": uuid.uuid4().hex, "studentNo": "A001", "password": "test-pass",
            "classId": None, "name": "待分班学生"})
        uid = created.json()["id"]
        headers = {"Authorization": f"Bearer {create_token(uid, 'student')}"}
        self.assertEqual(self.client.get(base, headers=headers).status_code, 403)
        self.assertEqual(self.client.post(base, json={"name": "无权限"}, headers=headers).status_code, 403)
        self.assertEqual(self.client.post(f"{base}/{self.room.id}/invite", headers=headers).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/assignments", headers=headers).json(), [])
        def join(value, auth=headers):
            return self.client.post(base + "/join", json={"inviteCode": value}, headers=auth)
        self.assertEqual(join(code, self.headers).status_code, 403)
        self.assertEqual(join("1234").status_code, 422)
        self.assertEqual(join(code.lower()).json()["className"], self.room.name)
        self.assertEqual(join(code).status_code, 200)
        self.assertEqual(join(other_code).status_code, 409)
        self.issue(self.room.id, code)
        self.assertEqual(join(code).status_code, 422)
        self.assertEqual(self.db.query(AuditEvent).filter_by(actor=uid, action="join_class").count(), 1)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers=headers).json()["className"], self.room.name)
        self.assertEqual([a["title"] for a in self.client.get("/api/v1/assignments", headers=headers).json()], [self.room.name])
        self.assertEqual([s["id"] for s in self.client.get(f"{base}/{self.room.id}/students", headers=self.teacher_headers).json()], [uid])


if __name__ == "__main__":
    unittest.main()
