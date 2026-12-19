import uuid
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.notification import Notification
from app.models.user import User, UserRole
from app.modules.auth.repository import AuthRepository
from app.modules.notifications.notify_ws import schedule_notification_push
from app.modules.notifications.chat_policy import is_chat_notification
from app.modules.notifications.repository import NotificationRepository

FINANCE_NOTIFICATION_TYPES = frozenset(
    {
        "finance_transaction_confirmed",
        "finance_summary",
    }
)


class NotificationService:
    def __init__(
        self,
        repository: NotificationRepository | None = None,
        users: AuthRepository | None = None,
    ) -> None:
        self._repo = repository or NotificationRepository()
        self._users = users or AuthRepository()

    def emit(
        self,
        db: Session,
        *,
        user_id: uuid.UUID,
        notification_type: str,
        title: str,
        body: str,
        link_path: str | None,
        dedupe_key: str,
    ) -> Notification | None:
        user = self._users.get_user_by_id(db, user_id)
        if user is None or not user.is_active:
            return None
        if is_chat_notification(notification_type, link_path):
            return None
        if notification_type in FINANCE_NOTIFICATION_TYPES and user.role != UserRole.SUPER_ADMIN:
            return None
        existing = self._repo.get_by_dedupe(db, user_id, dedupe_key)
        if existing:
            return existing
        row = Notification(
            user_id=user_id,
            notification_type=notification_type,
            title=title[:256],
            body=body[:512],
            link_path=link_path,
            dedupe_key=dedupe_key[:128],
        )
        try:
            self._repo.add(db, row)
            db.flush()
        except IntegrityError:
            db.rollback()
            return self._repo.get_by_dedupe(db, user_id, dedupe_key)
        schedule_notification_push(
            user_id,
            {
                "id": str(row.id),
                "notification_type": row.notification_type,
                "title": row.title,
                "body": row.body,
                "link_path": row.link_path,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            },
        )
        return row

    def list_notifications(
        self,
        db: Session,
        actor: User,
        after_id: uuid.UUID | None,
        limit: int,
        unread_only: bool,
    ) -> list[dict]:
        rows = self._repo.list_for_user(db, actor.id, after_id, min(limit, 100), unread_only)
        return [self._to_dict(n) for n in rows]

    def sync_since(
        self, db: Session, actor: User, since: datetime, limit: int
    ) -> list[dict]:
        rows = self._repo.list_since(db, actor.id, since, min(limit, 100))
        return [self._to_dict(n) for n in rows]

    def unread_count(self, db: Session, actor: User) -> int:
        return self._repo.count_unread(db, actor.id)

    def mark_read(self, db: Session, actor: User, notification_id: uuid.UUID) -> None:
        row = db.get(Notification, notification_id)
        if row is None or row.user_id != actor.id:
            raise HTTPException(status_code=404, detail="Not found")
        if is_chat_notification(row.notification_type, row.link_path):
            raise HTTPException(status_code=404, detail="Not found")
        ok = self._repo.mark_read(db, notification_id, actor.id)
        if not ok:
            raise HTTPException(status_code=404, detail="Not found")
        db.commit()

    def mark_all_read(self, db: Session, actor: User) -> int:
        n = self._repo.mark_all_read(db, actor.id)
        db.commit()
        return n

    def get_for_user(self, db: Session, actor: User, notification_id: uuid.UUID) -> dict:
        row = db.get(Notification, notification_id)
        if row is None or row.user_id != actor.id:
            raise HTTPException(status_code=404, detail="Not found")
        if is_chat_notification(row.notification_type, row.link_path):
            raise HTTPException(status_code=404, detail="Not found")
        return self._to_dict(row)

    def _to_dict(self, n: Notification) -> dict:
        return {
            "id": str(n.id),
            "notification_type": n.notification_type,
            "title": n.title,
            "body": n.body,
            "link_path": n.link_path,
            "read_at": n.read_at.isoformat() if n.read_at else None,
            "created_at": n.created_at.isoformat() if n.created_at else None,
        }
