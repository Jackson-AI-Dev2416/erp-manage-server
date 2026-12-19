import uuid

from sqlalchemy.orm import Session

from app.models.employee_sensitive import EmployeeProfileAudit


def record_profile_event(
    db: Session,
    profile_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    event_type: str,
    ip: str | None,
    detail: str | None = None,
) -> None:
    db.add(
        EmployeeProfileAudit(
            profile_id=profile_id,
            actor_user_id=actor_id,
            event_type=event_type,
            ip_address=ip,
            detail=detail,
        )
    )
