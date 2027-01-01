"""Local daily backup. Run with the backend venv. Never print connection strings."""
import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pymysql
from dotenv import dotenv_values
from sqlalchemy.engine import make_url
from executor.real_backend import legacy_student_database_name, student_database_name


ROOT = Path(__file__).resolve().parent


def backup():
    os.umask(0o077)
    root = Path(os.environ.get("SQLHW_BACKUP_DIR") or Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "SQLHomework" / "backups")
    folder = root / datetime.now().strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True, exist_ok=False)
    url = make_url(dotenv_values(ROOT / ".env")["DATABASE_URL"])
    env = dotenv_values(ROOT / "executor" / ".env")
    admin = dict(host=url.host, port=url.port or 3306, user=url.username, password=url.password)
    executor = dict(host=env.get("MYSQL_HOST", "127.0.0.1"), port=int(env.get("MYSQL_PORT", 3306)),
                    user=env["MYSQL_USER"], password=env["MYSQL_PASSWORD"])
    with pymysql.connect(**executor) as conn, conn.cursor() as cur:
        cur.execute("SHOW DATABASES")
        existing = {name for name, in cur}
    with pymysql.connect(**admin, database=url.database) as conn, conn.cursor() as cur:
        cur.execute("SELECT id, student_no FROM users WHERE role='student' AND student_no IS NOT NULL")
        accounts = cur.fetchall()
    executor_config = {"database": env["MYSQL_DATABASE"]}
    expected = set()
    for student_id, student_no in accounts:
        expected.add(legacy_student_database_name(executor_config, student_id))
        expected.add(student_database_name(executor_config, student_no))
    students = sorted(expected & existing)
    dump = shutil.which("mysqldump")
    if not dump:
        raise RuntimeError("mysqldump is required in PATH")
    for options, database in [(admin, url.database), *[(executor, db) for db in students]]:
        if not re.fullmatch(r"[A-Za-z0-9_]+", database):
            raise ValueError("Invalid schema name")
        with (folder / (database + ".sql")).open("xb") as output:
            subprocess.run([dump, "--single-transaction", "--no-tablespaces", "--skip-lock-tables",
                            "--set-gtid-purged=OFF", "--hex-blob", "-h", options["host"],
                            "-P", str(options["port"]), "-u", options["user"], database],
                           env=dict(os.environ, MYSQL_PWD=options["password"]), stdout=output, check=True)
    uploads = ROOT / (dotenv_values(ROOT / ".env").get("UPLOADS_DIR") or "uploads")
    if uploads.is_dir():
        shutil.make_archive(str(folder / "uploads"), "zip", uploads)
    checksums = {}
    for file in folder.iterdir():
        with file.open("rb") as stream:
            checksums[file.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    (folder / "manifest.json").write_text(json.dumps(checksums, indent=2), encoding="utf8")
    print("Validated backup files:", len(checksums), folder)


if __name__ == "__main__":
    backup()
