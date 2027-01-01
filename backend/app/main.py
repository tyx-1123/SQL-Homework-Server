import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from .config import get_settings
from .database import Base, SessionLocal, engine
from .models import SystemSetting, User
from .migrations import migrate
from .routers import assignments, attendance, auth, classes, demo, exports, grading, imports
from .routers import periods, projects, resources, sandbox, settings as settings_router, stats, submissions, users
from .security import hash_password

logger = logging.getLogger("sql-homework")
settings = get_settings()


def _bootstrap() -> None:
    db = SessionLocal()
    try:
        if db.get(SystemSetting, 1) is None:
            db.add(SystemSetting(id=1))
            db.commit()
        platform_admins = db.query(User).filter(User.platform_admin.is_(True)).all()
        if platform_admins:
            for user in platform_admins:
                user.role = "admin"
            db.commit()
        else:
            primary = (db.query(User).filter(User.account == settings.admin_account).first()
                       if settings.admin_account else None)
            if primary:
                primary.role = "admin"
                primary.platform_admin = True
                db.commit()
                logger.info("已保留现有平台管理员账号 %s", settings.admin_account)
            elif settings.admin_account and settings.admin_password:
                db.add(
                    User(
                        account=settings.admin_account,
                        name=settings.admin_name,
                        role="admin",
                        platform_admin=True,
                        password_hash=hash_password(settings.admin_password),
                    )
                )
                db.commit()
                logger.info("已创建初始管理员账号 %s", settings.admin_account)
            else:
                logger.warning("数据库中没有管理员，请在 .env 设置 ADMIN_ACCOUNT / ADMIN_PASSWORD 后重启")
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate_release()
    if not settings.demo_mode and settings.jwt_secret in ("", "change-me"):
        raise RuntimeError("请在 backend/.env 设置 JWT_SECRET")
    Path(settings.uploads_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.export_dir).mkdir(parents=True, exist_ok=True)
    try:
        Base.metadata.create_all(bind=engine)
        migrate()
    except OperationalError as exc:
        raise RuntimeError(
            "无法连接业务数据库，请先创建 DATABASE_URL 指定的数据库并检查账号密码"
        ) from exc
    _bootstrap()
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

Path(settings.uploads_dir).mkdir(parents=True, exist_ok=True)
reference_dir = Path(settings.uploads_dir) / "reference"
reference_dir.mkdir(parents=True, exist_ok=True)
app.mount("/uploads/reference", StaticFiles(directory=reference_dir), name="reference-images")


for router in (
    auth.router,
    assignments.router,
    attendance.router,
    resources.router,
    projects.router,
    periods.router,
    imports.router,
    submissions.router,
    sandbox.router,
    grading.router,
    exports.router,
    stats.router,
    classes.router,
    users.router,
    settings_router.router,
    demo.router,
):
    app.include_router(router, prefix="/api/v1")


@app.get("/api/v1/health")
def health():
    return {"ok": True, "service": settings.app_name}


@app.get("/api/v1/ready")
def ready():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="业务数据库不可用") from exc
    return {"ok": True, "database": "mysql"}
