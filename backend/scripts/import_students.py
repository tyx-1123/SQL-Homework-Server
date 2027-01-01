"""从 CSV 导入学生账号。

CSV 表头（UTF-8，可带 BOM）：
    学号,姓名,班级,初始密码

初始密码不能为空；留空时脚本会随机生成一次性密码并在结束时打印，
请通过安全渠道发给学生，首次登录后要求修改。

用法：
    .venv\\Scripts\\python.exe scripts\\import_students.py students.csv
    .venv\\Scripts\\python.exe scripts\\import_students.py students.csv --reset-password
"""

import argparse
import csv
import secrets
import string
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.models import ClassRoom, User  # noqa: E402
from app.security import hash_password  # noqa: E402

ALPHABET = string.ascii_letters + string.digits


def pick(row: dict, *keys: str) -> str:
    for key in keys:
        value = (row.get(key) or "").strip()
        if value:
            return value
    return ""


def generate_password() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(12))


def main(path: str, reset_password: bool) -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    created = updated = 0
    generated: list[tuple[str, str]] = []
    try:
        with open(path, newline="", encoding="utf-8-sig") as handle:
            for index, row in enumerate(csv.DictReader(handle), 2):
                student_no = pick(row, "学号", "student_no", "account")
                name = pick(row, "姓名", "name")
                class_name = pick(row, "班级", "class_name", "class")
                password = pick(row, "初始密码", "password")
                if not student_no or not name or not class_name:
                    print(f"第 {index} 行缺少学号/姓名/班级，已跳过")
                    continue
                if not password:
                    password = generate_password()
                    generated.append((student_no, password))

                room = db.query(ClassRoom).filter(ClassRoom.name == class_name).first()
                if room is None:
                    room = ClassRoom(name=class_name)
                    db.add(room)
                    db.flush()

                user = db.query(User).filter(User.account == student_no).first()
                if user is None:
                    db.add(
                        User(
                            account=student_no,
                            name=name,
                            role="student",
                            student_no=student_no,
                            password_hash=hash_password(password),
                            class_id=room.id,
                        )
                    )
                    created += 1
                else:
                    user.name = name
                    user.student_no = student_no
                    user.class_id = room.id
                    if reset_password:
                        user.password_hash = hash_password(password)
                    updated += 1
        db.commit()
    finally:
        db.close()

    print(f"导入完成：新增 {created} 人，更新 {updated} 人")
    if generated:
        print("以下账号使用了随机初始密码，请通过安全渠道发送：")
        for student_no, password in generated:
            print(f"  {student_no}  {password}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="从 CSV 导入学生账号")
    parser.add_argument("csv_path", help="CSV 文件路径")
    parser.add_argument("--reset-password", action="store_true", help="同时重置已有账号密码")
    args = parser.parse_args()
    main(args.csv_path, args.reset_password)
