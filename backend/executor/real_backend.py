"""MySQL executor for the local LangGraph workflow. Use a dedicated account.

/sandbox/execute stores interactive SQL in a database dedicated to the account.
/evaluate grades a whole SQL submission in a disposable database; it never
replays that submission into the account database.
"""

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
from collections import Counter, deque
import time
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import pymysql
    import sqlparse
    import sqlglot
    from sqlglot import exp
except ImportError as exc:
    raise SystemExit("Install backend/requirements.txt") from exc


MAX_BODY_BYTES = 1_000_000
MAX_SQL_BYTES = 500_000
MAX_STATEMENTS = 500
PREVIEW_ROWS = 100
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,62}$")
ALLOWED_PREFIXES = (
    "CREATE TABLE ", "CREATE VIEW ", "CREATE INDEX ", "CREATE UNIQUE INDEX ",
    "INSERT ", "REPLACE ", "UPDATE ", "DELETE ", "SELECT ", "WITH ",
)
FORBIDDEN = re.compile(
    r"\b(?:INTO\s+(?:OUTFILE|DUMPFILE)|LOAD\s+DATA|LOCAL\s+INFILE|"
    r"CALL|PROCEDURE|FUNCTION|TRIGGER|EVENT|USER|GRANT|REVOKE|"
    r"ALTER|DROP|TRUNCATE|CREATE\s+DATABASE|USE|SET\s+GLOBAL|"
    r"LOCK\s+TABLES|UNLOCK\s+TABLES|PREPARE|EXECUTE|DEALLOCATE)\b",
    re.I,
)
PROJECT_INSERT_ID = re.compile(r"SET\s+@[A-Za-z_][A-Za-z0-9_]{0,62}\s*=\s*LAST_INSERT_ID\s*\(\s*\)", re.I)


def configuration() -> dict:
    required = ("MYSQL_USER", "MYSQL_PASSWORD", "MYSQL_DATABASE", "TEST_BACKEND_TOKEN", "STUDENT_CONTEXT_SECRET")
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise ValueError("Missing environment variables: " + ", ".join(missing))
    database = os.environ["MYSQL_DATABASE"]
    if not NAME_RE.fullmatch(database):
        raise ValueError("MYSQL_DATABASE must contain only letters, digits, and underscores")
    if len(database) > 40:
        raise ValueError("MYSQL_DATABASE must be <= 40 characters to allow preview database names")
    port = int(os.environ.get("MYSQL_PORT", "3306"))
    scoped = os.environ.get("MYSQL_SCOPED_ACCOUNTS", "false").lower() == "true"
    if os.environ.get("ENVIRONMENT") == "production" and not scoped:
        raise ValueError("生产环境必须启用 MYSQL_SCOPED_ACCOUNTS")
    slots = int(os.environ.get("EXECUTOR_CONCURRENCY", "6"))
    quota = int(os.environ.get("STUDENT_DB_LIMIT_MB", "256"))
    if not 1 <= slots <= 64 or quota <= 0:
        raise ValueError("请检查执行器并发和学生库容量配置")
    return {
        "scoped": scoped, "slots": slots, "quota": quota * 1024 * 1024,
        "host": os.environ.get("MYSQL_HOST", "127.0.0.1"),
        "port": port,
        "user": os.environ["MYSQL_USER"],
        "password": os.environ["MYSQL_PASSWORD"],
        "database": database,
        "token": os.environ["TEST_BACKEND_TOKEN"],
        "student_context_secret": os.environ["STUDENT_CONTEXT_SECRET"],
    }


def connect(config: dict, database=None):
    return pymysql.connect(
        host=config["host"], port=config["port"], user=config["user"],
        password=config["password"], database=database, charset="utf8mb4",
        connect_timeout=10, read_timeout=60, write_timeout=60,
        autocommit=False, cursorclass=pymysql.cursors.Cursor,
    )


def quote_name(name: str) -> str:
    if not NAME_RE.fullmatch(name):
        raise ValueError("Invalid database name")
    return "`" + name + "`"


def parse_statements(sql: str, *, project=False) -> list[str]:
    if not isinstance(sql, str) or not sql.strip():
        raise ValueError("sql must be a nonempty string")
    if len(sql.encode("utf-8")) > MAX_SQL_BYTES:
        raise ValueError("SQL exceeds 500000 bytes")
    statements = []
    for part in sqlparse.split(sql):
        clean = sqlparse.format(part, strip_comments=True).strip().rstrip(";").strip()
        if not clean:
            continue
        normalized = " ".join(clean.upper().split())
        if project and PROJECT_INSERT_ID.fullmatch(clean) and "/*" not in part and "*/" not in part:
            statements.append(clean)
            continue
        if project and normalized in ("START TRANSACTION", "BEGIN", "ROLLBACK", "COMMIT", "SET NAMES UTF8MB4"):
            if "/*" in part or "*/" in part:
                raise ValueError("不支持块注释")
            if normalized != "SET NAMES UTF8MB4":
                statements.append(normalized)
            continue
        if not any(normalized.startswith(prefix) for prefix in ALLOWED_PREFIXES):
            raise ValueError("Statement type is not allowed: " + normalized[:80])
        if FORBIDDEN.search(clean):
            raise ValueError("Statement contains a forbidden operation")
        # MySQL permits executable comments such as /*!...*/; reject all block
        # comments instead of allowing the SQL server to interpret hidden SQL.
        if "/*" in part or "*/" in part:
            raise ValueError("Block comments are not allowed")
        # Do not allow explicit schema.table references in a testing workflow.
        # Normal alias.column and table.column references remain supported.
        if re.search(r"\b(?:FROM|JOIN|INTO|UPDATE|TABLE|VIEW)\s+`?\w+`?\s*\.\s*`?\w+", clean, re.I):
            raise ValueError("Explicit database-qualified object names are not allowed")
        # Validate all table nodes, including subqueries, CTEs and DDL references.
        parsed_sql = re.sub(r"^REPLACE\s+", "INSERT ", clean, flags=re.I)
        try:
            parsed = sqlglot.parse(parsed_sql, read="mysql")
        except (sqlglot.errors.SqlglotError, RecursionError) as exc:
            raise ValueError(f"Statement {len(statements)+1} failed: 无法解析 MySQL 语句") from exc
        if len(parsed) != 1 or not isinstance(parsed[0], (exp.Query, exp.Create, exp.Insert, exp.Delete, exp.Update)):
            raise ValueError("只支持查询与课程允许的建表、数据操作")
        if any(table.db or table.catalog for table in parsed[0].find_all(exp.Table)):
            raise ValueError("只能操作当前作业数据库")
        statements.append(clean)
        if len(statements) > MAX_STATEMENTS:
            raise ValueError("Too many SQL statements")
    if not statements:
        raise ValueError("No SQL statements found")
    return statements


def json_cell(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, (int, float, str, bool)) or value is None:
        return value
    return str(value)


def _execution_account(config, database):
    """Production provisioner grants a temporary login access to this database only."""
    if not config.get("scoped"):
        return config
    user = "sq_" + secrets.token_hex(12)
    password = secrets.token_urlsafe(32) + "Az1!"
    scope = quote_name(database).replace("_", "\\_")
    with connect(config) as admin, admin.cursor() as cursor:
        cursor.execute("CREATE USER %s@'%%' IDENTIFIED BY %s", (user, password))
        try:
            cursor.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, INDEX, REFERENCES "
                           f"ON {scope}.* TO %s@'%%'", (user,))
        except Exception:
            cursor.execute("DROP USER IF EXISTS %s@'%%'", (user,))
            raise
    return {**config, "user": user, "password": password}


def execute_statements(config: dict, database: str, statements: list[str], **limits) -> dict:
    account = _execution_account(config, database)
    try:
        return _execute(account, database, statements, **limits)
    finally:
        if account is not config:
            with connect(config) as admin, admin.cursor() as cursor:
                cursor.execute("DROP USER IF EXISTS %s@'%%'", (account["user"],))


def bounded_rows(cursor, row_limit, remaining, deadline):
    """Stream rows and drain each result without accumulating unbounded batches."""
    rows, truncated = [], False
    for row in cursor:
        if time.monotonic() >= deadline:
            raise ValueError("执行超时")
        if truncated or len(rows) >= row_limit:
            truncated = True
            continue
        values = [json_cell(cell) for cell in row]
        size = len(json.dumps(values, ensure_ascii=False).encode("utf-8")) + 2
        if size > remaining:
            truncated = True
            continue
        remaining -= size
        rows.append(values)
    return rows, truncated, remaining


def _execute(config: dict, database: str, statements: list[str], *,
                       row_limit=PREVIEW_ROWS, timeout_ms=5000, project=False) -> dict:
    conn = connect(config, database)
    last_result = {"columns": [], "rows": []}
    earlier = []
    remaining_bytes = 1024 * 1024
    deadline = time.monotonic() + timeout_ms / 1000
    def cancel_query():
        try:
            with connect(config) as control:
                control.kill(conn.thread_id())
        except pymysql.MySQLError:
            pass

    timer = threading.Timer(timeout_ms / 1000, cancel_query)
    timer.daemon = True
    timer.start()
    try:
        with conn.cursor(pymysql.cursors.SSCursor) as cursor:
            cursor.execute("SET SESSION innodb_lock_wait_timeout=%s, lock_wait_timeout=%s",
                           (max(1, timeout_ms // 1000),) * 2)
            for index, statement in enumerate(statements, 1):
                remaining = int((deadline - time.monotonic()) * 1000)
                if remaining < 1:
                    raise ValueError(f"Statement {index} failed: 执行超时")
                cursor.execute("SET SESSION max_execution_time=%s", (remaining,))
                try:
                    cursor.execute(statement)
                except pymysql.MySQLError as exc:
                    raise ValueError(f"Statement {index} failed: {exc}") from exc
                if time.monotonic() >= deadline:
                    raise ValueError(f"Statement {index} failed: 执行超时")
                if cursor.description:
                    rows, truncated, remaining_bytes = bounded_rows(cursor, row_limit, remaining_bytes, deadline)
                    if project and last_result["columns"] and len(earlier) < 4:
                        earlier.append(last_result)
                    last_result = {
                        "columns": [column[0] for column in cursor.description],
                        "rows": rows, "truncated": truncated,
                    }
                elif not project:
                    last_result = {"columns": [], "rows": []}
        timer.cancel()
        timer.join()
        if time.monotonic() >= deadline:
            raise ValueError("执行超时")
        conn.commit()
        if earlier:
            last_result["earlier"] = earlier
        return last_result
    except Exception as exc:
        if time.monotonic() >= deadline:
            raise ValueError("执行超时，请检查 SQL 或联系教师调整限制") from exc
        raise
    finally:
        timer.cancel()
        timer.join()
        # Closing the connection rolls back any outstanding transaction.
        conn.close()


def create_preview(config: dict, name: str) -> None:
    conn = connect(config)
    try:
        with conn.cursor() as cursor:
            cursor.execute("CREATE DATABASE " + quote_name(name) + " CHARACTER SET utf8mb4")
    finally:
        conn.close()


def student_database(config: dict, context: str) -> tuple[str, str]:
    if not isinstance(context, str):
        raise ValueError("student_context required")
    parts = context.split(".")
    if len(parts) not in (3, 4):
        raise ValueError("Invalid student_context")
    student_id = parts[0]
    student_no = None
    if len(parts) == 4:
        _, student_hex, expiry_text, signature = parts
        try:
            student_no = bytes.fromhex(student_hex).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as exc:
            raise ValueError("Invalid student number") from exc
        if not student_no or len(student_no) > 32:
            raise ValueError("Invalid student number")
        payload = ".".join(parts[:-1])
    else:
        _, expiry_text, signature = parts
        payload = f"{student_id}.{expiry_text}"
    if not re.fullmatch(r"[a-z0-9_-]{4,32}", student_id):
        raise ValueError("Invalid student identity")
    try:
        expiry = int(expiry_text)
    except ValueError as exc:
        raise ValueError("Invalid student_context expiry") from exc
    if expiry < time.time() or expiry > time.time() + 16 * 60:
        raise ValueError("Expired student_context")
    expected = hmac.new(config["student_context_secret"].encode(), payload.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        raise ValueError("Invalid student_context signature")
    database = (student_database_name(config, student_no) if student_no is not None
                else legacy_student_database_name(config, student_id))
    return student_id, database


def legacy_student_database_name(config: dict, student_id: str) -> str:
    digest = hashlib.sha256(student_id.encode()).hexdigest()[:16]
    return f"{config['database']}_preview_s_{digest}"


def student_database_name(config: dict, student_no: str) -> str:
    """Keep ordinary student numbers visible while safely encoding other values."""
    prefix = config["database"] + "_"
    slug = re.sub(r"[^A-Za-z0-9_]", "_", student_no)
    suffix = "" if slug == student_no else "_" + hashlib.sha256(student_no.encode("utf-8")).hexdigest()[:8]
    available = 63 - len(prefix) - len(suffix)
    if available < 1:
        raise ValueError("学生数据库基础名称过长，请缩短 MYSQL_DATABASE")
    if len(slug) > available:
        suffix = "_" + hashlib.sha256(student_no.encode("utf-8")).hexdigest()[:8]
        available = 63 - len(prefix) - len(suffix)
        slug = slug[:available]
    return prefix + slug + suffix


def ensure_student_database(config: dict, context: str) -> str:
    """Create a student-number schema and atomically move the former UUID schema."""
    parts = context.split(".") if isinstance(context, str) else []
    student_id, database = student_database(config, context)
    if len(parts) == 3:
        create_student_database(config, database)
        return database
    student_no = bytes.fromhex(parts[1]).decode("utf-8")
    legacy = legacy_student_database_name(config, student_id)
    create_student_database(config, database)
    if legacy == database:
        return database
    with connect(config) as conn, conn.cursor() as cursor:
        lock = "sqlhw_migrate_" + hashlib.sha256(student_id.encode()).hexdigest()[:32]
        cursor.execute("SELECT GET_LOCK(%s,20)", (lock,))
        if cursor.fetchone()[0] != 1:
            raise ValueError("学生数据库正在迁移，请稍后重试")
        try:
            cursor.execute("SELECT TABLE_NAME,TABLE_TYPE FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s",
                           (legacy,))
            old_objects = cursor.fetchall()
            if not old_objects:
                return database
            cursor.execute("SELECT TABLE_NAME,TABLE_TYPE FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s",
                           (database,))
            new_objects = cursor.fetchall()
            if new_objects:
                raise ValueError("检测到新学号数据库已存在内容，为保护两边数据已停止迁移，请联系管理员核对")
            if any(kind != "BASE TABLE" for _, kind in old_objects):
                raise ValueError("原学生库含视图等对象，已暂停迁移以保护数据，请联系管理员处理")
            names = [name for name, _ in old_objects]
            if len(names) > 2000 or any(not NAME_RE.fullmatch(name) for name in names):
                raise ValueError("原学生库对象数量或名称不符合迁移限制，已保留原数据")
            rename = ", ".join(f"{quote_name(legacy)}.{quote_name(name)} TO "
                               f"{quote_name(database)}.{quote_name(name)}"
                               for name in names)
            cursor.execute("RENAME TABLE " + rename)
        finally:
            cursor.execute("SELECT RELEASE_LOCK(%s)", (lock,))
    return database


def create_student_database(config: dict, name: str) -> None:
    conn = connect(config)
    try:
        with conn.cursor() as cursor:
            cursor.execute("CREATE DATABASE IF NOT EXISTS " + quote_name(name) + " CHARACTER SET utf8mb4")
    finally:
        conn.close()


def drop_preview(config: dict, name: str) -> None:
    conn = connect(config)
    try:
        with conn.cursor() as cursor:
            cursor.execute("DROP DATABASE IF EXISTS " + quote_name(name))
    finally:
        conn.close()


def read_schema(config: dict, database: str) -> list[dict]:
    connection = connect(config, database)
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT c.TABLE_NAME, c.COLUMN_NAME, c.COLUMN_TYPE, c.COLUMN_KEY, c.IS_NULLABLE, "
                "EXISTS (SELECT 1 FROM information_schema.KEY_COLUMN_USAGE k "
                "WHERE k.TABLE_SCHEMA=c.TABLE_SCHEMA AND k.TABLE_NAME=c.TABLE_NAME "
                "AND k.COLUMN_NAME=c.COLUMN_NAME AND k.REFERENCED_TABLE_NAME IS NOT NULL) "
                "FROM information_schema.COLUMNS c WHERE c.TABLE_SCHEMA=%s "
                "ORDER BY c.TABLE_NAME, c.ORDINAL_POSITION",
                (database,),
            )
            rows = cursor.fetchall()
    finally:
        connection.close()

    tables: dict[str, list[dict]] = {}
    for table, column, column_type, key, nullable, foreign in rows:
        tables.setdefault(table, []).append(
            {"name": column, "type": column_type, "nullable": nullable == "YES", "index": key or None,
             "foreign": bool(foreign), "key": "PK" if key == "PRI" else "FK" if foreign else None}
        )
    return [{"name": name, "columns": columns} for name, columns in tables.items()]


def project_statements(sql, views):
    """Project-only transaction controls and invoker-side expansion of simple SELECT views."""
    statements = []
    transaction = False
    expanded_bytes = 0
    for statement in parse_statements(sql, project=True):
        if PROJECT_INSERT_ID.fullmatch(statement):
            if not transaction:
                raise ValueError("仅支持在事务内记录新插入的编号")
        elif statement in ("START TRANSACTION", "BEGIN", "ROLLBACK", "COMMIT"):
            start = statement in ("START TRANSACTION", "BEGIN")
            if transaction == start:
                raise ValueError("请在同一道题中成对使用 START TRANSACTION 与 COMMIT 或 ROLLBACK")
            transaction = start
        else:
            node = sqlglot.parse_one(statement, read="mysql")
            if isinstance(node, exp.Create) and transaction:
                raise ValueError("事务内不能执行会隐式提交的建表或建视图语句")
            view = isinstance(node, exp.Create) and node.kind == "VIEW"
            target = node.expression if view else node
            if view and (not isinstance(node.this, exp.Table) or not isinstance(target, exp.Query)):
                raise ValueError("只支持 CREATE VIEW 名称 AS 查询")
            changed = False
            if views:
                for table in list(target.find_all(exp.Table)):
                    ref = views.get(table.name.casefold())
                    if ref is not None:
                        if not isinstance(target, exp.Query):
                            raise ValueError("模拟视图只支持读取")
                        query, size = ref
                        expanded_bytes += size
                        if expanded_bytes > MAX_SQL_BYTES:
                            raise ValueError("视图展开后超过 SQL 大小上限")
                        table.replace(query.copy().subquery(table.alias_or_name))
                        changed = True
            if view:
                if node.this.name.casefold() in views:
                    raise ValueError("视图名称重复")
                query_sql = target.sql(dialect="mysql")
                views[node.this.name.casefold()] = (target, len(query_sql.encode()))
                statement = "SELECT * FROM (" + query_sql + ") AS check_view LIMIT 0"
            elif changed:
                statement = node.sql(dialect="mysql")
            if len(statement.encode()) > MAX_SQL_BYTES:
                raise ValueError("视图展开后超过 SQL 大小上限")
        statements.append(statement)
    if transaction or not statements or len(statements) > MAX_STATEMENTS:
        raise ValueError("请检查 SQL 数量和事务是否已明确提交或回滚")
    return statements


def check_quota(config, database, source=None):
    # MySQL table statistics are approximate. Enforce a separate disk quota on the DB host.
    if not config.get("quota"):
        return
    with connect(config) as db, db.cursor() as cur:
        cur.execute("SELECT COALESCE(SUM(DATA_LENGTH + INDEX_LENGTH), 0) FROM information_schema.TABLES "
                    "WHERE TABLE_SCHEMA IN (%s,%s)", (database, source or database))
        if cur.fetchone()[0] >= config["quota"]:
            raise ValueError("学生数据库已达容量上限，请联系教师处理")


def publish_project(config, source, database, prefix, results):
    """Only publish a version via one atomic rename. Never overwrite existing student tables."""
    create_student_database(config, database)
    with connect(config, source) as db, db.cursor() as cur:
        cur.execute("SHOW FULL TABLES WHERE Table_type = 'BASE TABLE'")
        tables = [row[0] for row in cur.fetchall()]
        if len(tables) > 100 or any(not NAME_RE.fullmatch(t) or len(t) + len(prefix) > 63 for t in tables):
            raise ValueError("大作业最多 100 张表，表名请使用不超过 48 位的英文字母、数字和下划线")
        if "question_results" in [t.lower() for t in tables]:
            raise ValueError("question_results 为系统保留表名")
        cur.execute("CREATE TABLE question_results (question_no INT PRIMARY KEY, result_json JSON NOT NULL)")
        for index, result in enumerate(results, 1):
            cur.execute("INSERT INTO question_results VALUES (%s,%s)", (index, json.dumps(result, ensure_ascii=False)))
        db.commit()
        check_quota(config, database, source)
        tables.append("question_results")
        cur.execute("SELECT 1 FROM information_schema.tables WHERE table_schema=%s AND table_name=%s",
                    (database, prefix + "question_results"))
        if not cur.fetchone():
            names = [f"{quote_name(t)} TO {quote_name(database)}.{quote_name(prefix+t)}" for t in tables]
            cur.execute("RENAME TABLE " + ", ".join(names))


def project_evidence(config, body):
    """Read only non-sensitive execution flags for reports created before diagnostics v2."""
    database = ensure_student_database(config, body.get("student_context"))
    key = body.get("id", "")
    if not re.fullmatch(r"[0-9a-f]{32}", key):
        raise ValueError("大作业标识无效")
    table = quote_name("p_" + key[:12] + "_question_results")
    with connect(config, database) as db, db.cursor() as cur:
        cur.execute("SELECT question_no, JSON_TYPE(result_json->'$.result_preview.columns'), "
                    "JSON_TYPE(result_json->'$.result_preview.rows'), "
                    "result_json->>'$.documentOnly', result_json->>'$.views', "
                    "JSON_CONTAINS_PATH(result_json, 'one', '$.error') "
                    f"FROM {table} ORDER BY question_no LIMIT 20")
        rows = cur.fetchall()
    return {"results": [
        {"number": number, "verified": cols == "ARRAY" and rows_type == "ARRAY" and not error,
         "documentOnly": doc == "true", "views": views == "true", "error": bool(error)}
        for number, cols, rows_type, doc, views, error in rows
    ]}


def probe_query(payload, views, run):
    """Run only a single read-only SELECT, through the usual validator and limits."""
    kind, sql = payload.get("probe"), payload.get("sql")
    if kind not in ("procedure", "cursor") or not isinstance(sql, str):
        raise ValueError("未知查询验证方式")
    fallback = {"documentOnly": True, "probeFailed": True}
    try:
        statements = project_statements(sql, views.copy())
        if len(statements) != 1 or not re.match(r"^SELECT\s", statements[0], re.I):
            return fallback
        parsed = sqlglot.parse_one(statements[0], read="mysql")
        if not isinstance(parsed, exp.Select) or parsed.find(exp.Into, exp.Lock, exp.Parameter, exp.Anonymous):
            return fallback
        if kind == "cursor":
            statements = [parsed.limit(0).sql(dialect="mysql")]
        preview = run(statements)
        if len(json.dumps(preview, ensure_ascii=False).encode()) > 160000:
            return fallback
        return {"documentOnly": True, "probe": kind, "result_preview": preview}
    except (ValueError, sqlglot.errors.SqlglotError, RecursionError):
        return fallback


def evaluate_project(config, body):
    _, student_db = student_database(config, body.get("student_context"))
    key, questions = body.get("id", ""), body.get("questions")
    if not re.fullmatch(r"[0-9a-f]{32}", key) or not isinstance(questions, list) or not 1 <= len(questions) <= 20:
        raise ValueError("大作业标识或题目数量无效")
    prefix = "p_" + key[:12] + "_"
    timeout = min(60000, max(500, int(body.get("timeout_ms", 5000))))
    temp = config["database"] + "_preview_" + secrets.token_hex(6)
    views, results = {}, []
    create_preview(config, temp)
    try:
        def run(statements):
            return execute_statements(config, temp, statements, project=True, timeout_ms=timeout)

        setup = body.get("setup", "")
        if setup.strip():
            run(project_statements(setup, views))
        for sql in questions:
            if isinstance(sql, dict) and body.get("practice") is True:
                results.append(probe_query(sql, views, run))
                continue
            if sql is None and body.get("practice") is True:
                results.append({"documentOnly": True})
                continue
            local_views = views.copy()
            statements = None
            try:
                statements = project_statements(sql, local_views)
                preview = run(statements)
                if len(json.dumps(preview, ensure_ascii=False).encode()) > 160000:
                    preview = {"columns": [], "rows": [], "truncated": True}
                results.append({"result_preview": preview, "rollback": "ROLLBACK" in statements,
                                "views": len(local_views) > len(views)})
                views = local_views
            except (ValueError, sqlglot.errors.SqlglotError) as exc:
                results.append({"error": str(exc)[:500], "rejected": statements is None})
        schema = read_schema(config, temp)
        publish_project(config, temp, student_db, prefix, results)
        return {"prefix": prefix, "results": results, "schema": schema}
    finally:
        drop_preview(config, temp)


class State:
    def __init__(self, config: dict):
        self.config = config
        self.lock = threading.Lock()
        self.events = deque(maxlen=300)
        self.counts = Counter()
        self.slots = threading.BoundedSemaphore(config.get("slots", 6))

    def record(self, kind: str, **fields) -> None:
        with self.lock:
            self.counts[kind] += 1
            self.events.append({"kind": kind, "time": datetime.now().isoformat(), **fields})

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "counts": {kind: self.counts[kind]
                           for kind in ("sandbox_session", "sandbox_execute", "evaluate", "error")},
                "events": list(self.events),
            }


class Handler(BaseHTTPRequestHandler):
    server_version = "SQLHomeworkExecutor/1.0"

    @property
    def state(self) -> State:
        return self.server.state

    def send_json(self, code: int, data: dict) -> None:
        encoded = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def authorized(self) -> bool:
        expected = "Bearer " + self.state.config["token"]
        if secrets.compare_digest(self.headers.get("Authorization", ""), expected):
            return True
        self.send_json(401, {"error": "unauthorized"})
        return False

    def read_json(self):
        if self.headers.get_content_type() != "application/json":
            self.send_json(415, {"error": "Content-Type must be application/json"})
            return None
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self.send_json(411, {"error": "Content-Length required"})
            return None
        if length < 1 or length > MAX_BODY_BYTES:
            self.send_json(413, {"error": "Invalid body size"})
            return None
        try:
            value = json.loads(self.rfile.read(length))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.send_json(400, {"error": "Invalid JSON"})
            return None
        if not isinstance(value, dict):
            self.send_json(400, {"error": "JSON object required"})
            return None
        return value

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/health":
            try:
                conn = connect(self.state.config, self.state.config["database"])
                conn.close()
                self.send_json(200, {"ok": True, "mode": "mysql", "database": self.state.config["database"]})
            except pymysql.MySQLError as exc:
                self.send_json(503, {"ok": False, "error": str(exc)})
            return
        if not self.authorized():
            return
        if path == "/events":
            self.send_json(200, self.state.snapshot())

    def do_POST(self) -> None:
        if not self.state.slots.acquire(blocking=False):
            self.send_json(503, {"error": "执行器繁忙，请稍后重试"})
            return
        try:
            self.connection.settimeout(30)
            self.handle_post()
        finally:
            self.state.slots.release()

    def handle_post(self) -> None:
        if not self.authorized():
            return
        path = self.path.split("?", 1)[0]
        if path not in ("/evaluate", "/project/evaluate", "/project/evidence", "/reference/preview", "/student/ensure",
                        "/sandbox/session", "/sandbox/execute", "/sandbox/explain"):
            self.send_json(404, {"error": "not found"})
            return
        body = self.read_json()
        if body is None:
            return
        if path == "/student/ensure":
            self.ensure_student(body)
        elif path == "/project/evidence":
            try:
                self.send_json(200, project_evidence(self.state.config, body))
            except (ValueError, pymysql.MySQLError):
                self.send_json(404, {"message": "未找到历史执行记录"})
        elif path == "/project/evaluate":
            try:
                self.send_json(200, evaluate_project(self.state.config, body))
            except (ValueError, sqlglot.errors.SqlglotError) as exc:
                self.send_json(422, {"kind": "sql_error", "message": str(exc)[:500]})
            except pymysql.MySQLError:
                self.send_json(503, {"message": "大作业数据库暂不可用，请检查服务和权限"})
        elif path == "/evaluate":
            self.evaluate(body)
        elif path == "/reference/preview":
            self.reference_preview(body)
        elif path == "/sandbox/session":
            self.sandbox_session(body)
        elif path == "/sandbox/execute":
            self.sandbox_execute(body)
        elif path == "/sandbox/explain":
            self.sandbox_explain(body)
        else:
            self.send_json(404, {"error": "not found"})

    def ensure_student(self, body: dict) -> None:
        try:
            student_id, database = student_database(self.state.config, body.get("student_context"))
            database = ensure_student_database(self.state.config, body.get("student_context"))
            connection = connect(self.state.config, database)
            connection.close()
            self.send_json(200, {"status": "ready", "student_id": student_id, "database": database})
        except (ValueError, pymysql.MySQLError) as exc:
            self.send_json(422, {"status": "error", "message": str(exc)})

    def sandbox_session(self, body: dict) -> None:
        try:
            student_id, database = student_database(self.state.config, body.get("student_context"))
            database = ensure_student_database(self.state.config, body.get("student_context"))
            schema = read_schema(self.state.config, database)
            self.state.record("sandbox_session", student_id=student_id, database=database)
            self.send_json(200, {"status": "ready", "student_id": student_id,
                                 "database": database, "schema": schema})
        except (ValueError, pymysql.MySQLError) as exc:
            self.send_json(422, {"status": "error", "message": str(exc)})

    def sandbox_execute(self, body: dict) -> None:
        try:
            student_id, database = student_database(self.state.config, body.get("student_context"))
            statements = parse_statements(body.get("sql"))
            database = ensure_student_database(self.state.config, body.get("student_context"))
            if any(not re.match(r"^(SELECT|SHOW|DESC|DESCRIBE|EXPLAIN)\b", s, re.I) for s in statements):
                check_quota(self.state.config, database)
            started = time.perf_counter()
            preview = execute_statements(
                self.state.config, database, statements,
                row_limit=min(1000, max(10, int(body.get("row_limit", 100)))),
                timeout_ms=min(60_000, max(500, int(body.get("timeout_ms", 5000)))),
            )
            cost_ms = int((time.perf_counter() - started) * 1000)
            self.state.record("sandbox_execute", student_id=student_id,
                              database=database, statements=len(statements))
            self.send_json(200, {
                "ok": True,
                "message": f"Query OK, {len(preview['rows'])} rows in set ({cost_ms} ms)",
                "result": {**preview, "cost_ms": cost_ms},
                "schema": read_schema(self.state.config, database) if any(
                    s.upper().startswith("CREATE") for s in statements) else None,
            })
        except (ValueError, pymysql.MySQLError) as exc:
            self.state.record("error", stage="sandbox_execute", message=str(exc))
            match = re.match(r"Statement (\d+) failed", str(exc))
            line = None
            if match:
                sql = body["sql"]
                offset = 0
                for n, part in enumerate(sqlparse.split(sql), 1):
                    pos = sql.find(part, offset)
                    if n == int(match[1]):
                        line = sql.count("\n", 0, pos) + 1
                        break
                    offset = pos + len(part)
            self.send_json(422, {"ok": False, "message": str(exc), "error_line": line})

    def sandbox_explain(self, body: dict) -> None:
        try:
            database = ensure_student_database(self.state.config, body.get("student_context"))
            statements = parse_statements(body.get("sql"))
            if len(statements) != 1:
                raise ValueError("执行计划只支持单条查询语句")
            normalized = " ".join(statements[0].upper().split())
            if not (normalized.startswith("SELECT ") or normalized.startswith("WITH ")):
                raise ValueError("执行计划只支持 SELECT / WITH 查询")
            plan = execute_statements(self.state.config, database, ["EXPLAIN " + statements[0]], row_limit=50)
            header, data = plan["columns"], plan["rows"]
            lines = [" | ".join(header)]
            for row in data:
                lines.append(" | ".join("-" if cell is None else str(cell) for cell in row))
            self.send_json(200, {"ok": True, "explain": "\n".join(lines)})
        except (ValueError, pymysql.MySQLError) as exc:
            self.send_json(422, {"ok": False, "message": str(exc)})

    def evaluate(self, body: dict) -> None:
        """Run a complete submission once in an empty disposable database."""
        try:
            student_id, _ = student_database(self.state.config, body.get("student_context"))
            ensure_student_database(self.state.config, body.get("student_context"))
            statements = parse_statements(body.get("sql"))
            if body.get("fixture"):
                if len(statements) != 1 or sqlparse.parse(statements[0])[0].get_type() != "SELECT":
                    raise ValueError("查询类作业只接受一条 SELECT 语句")
                statements = parse_statements(body["fixture"]) + statements
            timeout = min(60000, max(500, int(body.get("timeout_ms", 5000))))
            preview = self.run_disposable(statements, timeout)
            response = {"status": "evaluated", "result_preview": preview}
            reference_sql = body.get("reference_sql")
            if reference_sql:
                try:
                    if body.get("fixture"):
                        reference_sql = body["fixture"].rstrip().rstrip(";") + "\n;\n" + reference_sql
                    response["reference_preview"] = self.run_reference(reference_sql, timeout)
                except (ValueError, pymysql.MySQLError):
                    response["reference_error"] = "标准 SQL 未能生成有效结果"
            self.state.record("evaluate", student_id=student_id, statements=len(statements))
            self.send_json(200, response)
        except ValueError as exc:
            self.state.record("error", stage="evaluate", message=str(exc))
            self.send_json(422, {"status": "error", "message": str(exc), "kind": "sql_error"})
        except pymysql.MySQLError as exc:
            self.state.record("error", stage="evaluate", message=str(exc))
            self.send_json(503, {"status": "error", "message": "评估数据库暂不可用"})

    def run_disposable(self, statements: list[str], timeout_ms=5000) -> dict:
        preview_db = f"{self.state.config['database']}_preview_{secrets.token_hex(6)}"
        create_preview(self.state.config, preview_db)
        try:
            return execute_statements(self.state.config, preview_db, statements, timeout_ms=timeout_ms)
        finally:
            drop_preview(self.state.config, preview_db)

    def run_reference(self, sql: str, timeout_ms=5000) -> dict:
        result = self.run_disposable(parse_statements(sql), timeout_ms)
        if not result["columns"]:
            raise ValueError("标准 SQL 最后一条语句必须返回结果表")
        if result.get("truncated"):
            raise ValueError(f"标准 SQL 结果超过 {PREVIEW_ROWS} 行，当前无法自动比对")
        return result

    def reference_preview(self, body: dict) -> None:
        try:
            result = self.run_reference(body.get("sql"))
            self.send_json(200, {"status": "evaluated", "result_preview": result})
        except ValueError as exc:
            self.send_json(422, {"status": "error", "message": str(exc), "kind": "sql_error"})
        except pymysql.MySQLError:
            self.send_json(503, {"status": "error", "message": "标准 SQL 预览数据库暂不可用"})

    def log_message(self, fmt: str, *args) -> None:
        print(f"{self.address_string()} - {fmt % args}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="SQL homework LangGraph MySQL executor")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    config = configuration()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.state = State(config)
    print(f"MySQL backend on http://{args.host}:{args.port}; database={config['database']}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
