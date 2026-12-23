"""The audit log."""

from sqlalchemy.orm import Session

from ..common.models import AuditLog


def record(db: Session, action: str, *, user_id: str | None = None, target: str = "", ip: str = "",
           detail: dict | None = None, suspicious: bool = False) -> None:
    db.add(AuditLog(user_id=user_id, action=action, target=target[:255], ip=ip[:64], detail=detail or {},
                    suspicious=suspicious))
