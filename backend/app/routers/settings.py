from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import require_platform
from ..models import AuditEvent, SystemSetting, User
from ..schemas import SettingsIn, SettingsOut

router = APIRouter(prefix="/settings", tags=["settings"])


def _get_or_create(db: Session) -> SystemSetting:
    row = db.get(SystemSetting, 1)
    if row is None:
        row = SystemSetting(id=1)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


@router.get("", response_model=SettingsOut)
def get_settings(admin: User = Depends(require_platform), db: Session = Depends(get_db)):
    return _get_or_create(db)


@router.put("", response_model=SettingsOut)
def update_settings(
    payload: SettingsIn,
    admin: User = Depends(require_platform),
    db: Session = Depends(get_db),
):
    row = _get_or_create(db)
    row.pass_score = payload.pass_score
    row.max_submissions_per_day = payload.max_submissions_per_day
    row.sandbox_timeout_ms = payload.sandbox_timeout_ms
    row.sandbox_row_limit = payload.sandbox_row_limit
    row.model_name = payload.model_name
    db.add(AuditEvent(actor=admin.id, action="settings", target="1", details=payload.model_dump()))
    db.commit()
    db.refresh(row)
    return row
