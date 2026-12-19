import uuid
from datetime import datetime

from sqlalchemy import Select, and_, func, not_, or_, select
from sqlalchemy.orm import Session

from app.models.notification import Notification
class NotificationRepository:
    @staticmethod
    def _web_inbox_clause():
        chat_type = Notification.notification_type
        link = Notification.link_path
        return and_(
            not_(chat_type.like("chat_%")),
            not_(chat_type.like("messenger_%")),
            chat_type.not_in(("chat", "chat_message", "chat_unread", "new_chat_message")),
            or_(
                link.is_(None),
                and_(not_(link.like("/chat%")), not_(link.like("/admin/chat%"))),
            ),
        )

    def add(self, db: Session, row: Notification) -> Notification:
        db.add(row)
        db.flush()
        return row

    def get_by_dedupe(self, db: Session, user_id: uuid.UUID, dedupe_key: str) -> Notification | None:
        stmt = select(Notification).where(
            Notification.user_id == user_id,
            Notification.dedupe_key == dedupe_key,
        )
        return db.scalars(stmt).first()

    def list_for_user(
        self,
        db: Session,
        user_id: uuid.UUID,
        after_id: uuid.UUID | None,
        limit: int,
        unread_only: bool,
    ) -> list[Notification]:
        stmt: Select[tuple[Notification]] = select(Notification).where(
            Notification.user_id == user_id,
            self._web_inbox_clause(),
        )
        if unread_only:
            stmt = stmt.where(Notification.read_at.is_(None))
        if after_id:
            pivot = db.get(Notification, after_id)
            if pivot:
                stmt = stmt.where(Notification.created_at < pivot.created_at)
        stmt = stmt.order_by(Notification.created_at.desc()).limit(limit)
        return list(db.scalars(stmt).all())

    def list_since(
        self, db: Session, user_id: uuid.UUID, since: datetime, limit: int
    ) -> list[Notification]:
        stmt = (
            select(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.created_at >= since,
                self._web_inbox_clause(),
            )
            .order_by(Notification.created_at.asc())
            .limit(limit)
        )
        return list(db.scalars(stmt).all())

    def count_unread(self, db: Session, user_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.read_at.is_(None),
                self._web_inbox_clause(),
            )
        )
        return int(db.scalar(stmt) or 0)

    def mark_read(self, db: Session, notification_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        row = db.get(Notification, notification_id)
        if row is None or row.user_id != user_id:
            return False
        from datetime import timezone

        if row.read_at is None:
            row.read_at = datetime.now(timezone.utc)
        return True

    def mark_all_read(self, db: Session, user_id: uuid.UUID) -> int:
        rows = db.scalars(
            select(Notification).where(
                Notification.user_id == user_id,
                Notification.read_at.is_(None),
                self._web_inbox_clause(),
            )
        ).all()
        from datetime import timezone

        now = datetime.now(timezone.utc)
        for r in rows:
            r.read_at = now
        return len(rows)
