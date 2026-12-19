from sqlalchemy.orm import Session

from app.models import AuditLog


def log(db: Session, action: str, *, ticket_id: int | None = None,
        user_id: int | None = None, detail: str = "") -> None:
    """Add an audit row to the current transaction (caller commits)."""
    db.add(AuditLog(action=action, ticket_id=ticket_id, user_id=user_id, detail=detail))
