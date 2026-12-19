import uuid

from sqlalchemy.orm import Session

from app.models.audit_event import AuditEvent


class AuditRepository:
    def record(
        self,
        db: Session,
        event_type: str,
        actor_user_id: uuid.UUID | None,
        target_user_id: uuid.UUID | None,
        ip_address: str | None,
        detail: str | None = None,
    ) -> None:
        db.add(
            AuditEvent(
                event_type=event_type,
                actor_user_id=actor_user_id,
                target_user_id=target_user_id,
                ip_address=ip_address,
                detail=detail,
            )
        )
