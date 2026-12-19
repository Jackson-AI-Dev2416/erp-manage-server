import uuid

from sqlalchemy.orm import Session

from app.modules.audit.repository import AuditRepository


class AuditService:
    def __init__(self, repository: AuditRepository | None = None) -> None:
        self._repo = repository or AuditRepository()

    def login_success(
        self, db: Session, user_id: uuid.UUID, ip: str, login_id: str
    ) -> None:
        self._repo.record(
            db, "login.success", user_id, user_id, ip, f"login_id={login_id}"
        )

    def login_failure(self, db: Session, ip: str, login_id: str) -> None:
        self._repo.record(
            db, "login.failure", None, None, ip, f"login_id={login_id}"
        )

    def access_denied(
        self,
        db: Session,
        actor_id: uuid.UUID | None,
        ip: str,
        detail: str,
    ) -> None:
        self._repo.record(db, "access.denied", actor_id, None, ip, detail)

    def user_created(
        self,
        db: Session,
        actor_id: uuid.UUID,
        target_id: uuid.UUID,
        ip: str,
        login_id: str,
    ) -> None:
        self._repo.record(
            db,
            "user.created",
            actor_id,
            target_id,
            ip,
            f"login_id={login_id}",
        )

    def user_deactivated(
        self, db: Session, actor_id: uuid.UUID, target_id: uuid.UUID, ip: str
    ) -> None:
        self._repo.record(db, "user.deactivated", actor_id, target_id, ip, None)

    def user_role_changed(
        self,
        db: Session,
        actor_id: uuid.UUID,
        target_id: uuid.UUID,
        ip: str,
        new_role: str,
    ) -> None:
        self._repo.record(
            db,
            "user.role_changed",
            actor_id,
            target_id,
            ip,
            f"role={new_role}",
        )

    def password_reset(
        self, db: Session, actor_id: uuid.UUID, target_id: uuid.UUID, ip: str
    ) -> None:
        self._repo.record(db, "user.password_reset", actor_id, target_id, ip, None)

    def totp_enabled(self, db: Session, user_id: uuid.UUID, ip: str) -> None:
        self._repo.record(db, "totp.enabled", user_id, user_id, ip, None)

    def totp_disabled(self, db: Session, user_id: uuid.UUID, ip: str) -> None:
        self._repo.record(db, "totp.disabled", user_id, user_id, ip, None)

    def totp_recovery_used(self, db: Session, user_id: uuid.UUID, ip: str) -> None:
        self._repo.record(db, "totp.recovery_used", user_id, user_id, ip, None)
