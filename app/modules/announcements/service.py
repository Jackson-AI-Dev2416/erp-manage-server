import uuid
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.announcement import Announcement, AnnouncementRevision, AnnouncementStatus
from app.models.user import User, UserRole
from app.modules.announcements.repository import AnnouncementRepository
from app.modules.auth.repository import AuthRepository
from app.modules.notifications.service import NotificationService


class AnnouncementService:
    def __init__(
        self,
        repository: AnnouncementRepository | None = None,
        users: AuthRepository | None = None,
        notifications: NotificationService | None = None,
    ) -> None:
        self._repo = repository or AnnouncementRepository()
        self._users = users or AuthRepository()
        self._notify = notifications or NotificationService()

    def _can_write(self, actor: User) -> bool:
        return actor.role in (UserRole.SUPER_ADMIN, UserRole.EMPLOYEE_ADMIN)

    def list_announcements(self, db: Session, actor: User, q: str | None) -> list[dict]:
        rows = self._repo.list_visible(db, q, self._can_write(actor), 100)
        if not self._can_write(actor):
            rows = [r for r in rows if r.status == AnnouncementStatus.PUBLISHED]
        return [self._to_dict(r, actor, db) for r in rows]

    def get(self, db: Session, actor: User, announcement_id: uuid.UUID) -> dict:
        row = self._repo.get(db, announcement_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Not found")
        if row.status != AnnouncementStatus.PUBLISHED and not self._can_write(actor):
            raise HTTPException(status_code=404, detail="Not found")
        return self._to_dict(row, actor, db, include_body=True)

    def create(self, db: Session, actor: User, data: dict) -> dict:
        if not self._can_write(actor):
            raise HTTPException(status_code=403, detail="Forbidden")
        row = Announcement(
            title=data["title"],
            body=data["body"],
            is_pinned=bool(data.get("is_pinned", False)),
            status=AnnouncementStatus.DRAFT,
            created_by_user_id=actor.id,
            updated_by_user_id=actor.id,
        )
        self._repo.add(db, row)
        db.commit()
        db.refresh(row)
        return self._to_dict(row, actor, db, include_body=True)

    def update(self, db: Session, actor: User, announcement_id: uuid.UUID, data: dict) -> dict:
        if not self._can_write(actor):
            raise HTTPException(status_code=403, detail="Forbidden")
        row = self._repo.get(db, announcement_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Not found")
        self._repo.add_revision(
            db,
            AnnouncementRevision(
                announcement_id=row.id,
                title=row.title,
                body=row.body,
                revised_by_user_id=actor.id,
            ),
        )
        if "title" in data:
            row.title = data["title"]
        if "body" in data:
            row.body = data["body"]
        if "is_pinned" in data:
            row.is_pinned = bool(data["is_pinned"])
        row.updated_by_user_id = actor.id
        row.version += 1
        db.commit()
        db.refresh(row)
        return self._to_dict(row, actor, db, include_body=True)

    def publish(self, db: Session, actor: User, announcement_id: uuid.UUID) -> dict:
        if not self._can_write(actor):
            raise HTTPException(status_code=403, detail="Forbidden")
        row = self._repo.get(db, announcement_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Not found")
        row.status = AnnouncementStatus.PUBLISHED
        row.published_at = datetime.now(timezone.utc)
        row.updated_by_user_id = actor.id
        for u in self._users.list_users(db):
            if not u.is_active:
                continue
            self._notify.emit(
                db,
                user_id=u.id,
                notification_type="announcement_published",
                title="새 공지사항",
                body=row.title[:500],
                link_path=f"/announcements/{row.id}",
                dedupe_key=f"announcement:{row.id}:{u.id}",
            )
        db.commit()
        db.refresh(row)
        return self._to_dict(row, actor, db, include_body=True)

    def archive(self, db: Session, actor: User, announcement_id: uuid.UUID) -> dict:
        if not self._can_write(actor):
            raise HTTPException(status_code=403, detail="Forbidden")
        row = self._repo.get(db, announcement_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Not found")
        row.status = AnnouncementStatus.ARCHIVED
        row.updated_by_user_id = actor.id
        db.commit()
        db.refresh(row)
        return self._to_dict(row, actor, db, include_body=True)

    def mark_read(self, db: Session, actor: User, announcement_id: uuid.UUID) -> None:
        row = self._repo.get(db, announcement_id)
        if row is None or (
            row.status != AnnouncementStatus.PUBLISHED and not self._can_write(actor)
        ):
            raise HTTPException(status_code=404, detail="Not found")
        self._repo.mark_read(db, announcement_id, actor.id)
        db.commit()

    def revisions(self, db: Session, actor: User, announcement_id: uuid.UUID) -> list[dict]:
        if not self._can_write(actor):
            raise HTTPException(status_code=403, detail="Forbidden")
        return [
            {
                "id": str(r.id),
                "title": r.title,
                "body": r.body,
                "revised_by_user_id": str(r.revised_by_user_id) if r.revised_by_user_id else None,
                "revised_at": r.revised_at.isoformat(),
            }
            for r in self._repo.list_revisions(db, announcement_id)
        ]

    def _to_dict(
        self, row: Announcement, actor: User, db: Session, include_body: bool = False
    ) -> dict:
        from sqlalchemy import select

        from app.models.announcement import AnnouncementRead

        read_row = db.scalars(
            select(AnnouncementRead).where(
                AnnouncementRead.announcement_id == row.id,
                AnnouncementRead.user_id == actor.id,
            )
        ).first()
        d = {
            "id": str(row.id),
            "title": row.title,
            "is_pinned": row.is_pinned,
            "status": row.status.value,
            "published_at": row.published_at.isoformat() if row.published_at else None,
            "publish_ends_at": row.publish_ends_at.isoformat() if row.publish_ends_at else None,
            "created_by_user_id": str(row.created_by_user_id) if row.created_by_user_id else None,
            "updated_at": row.updated_at.isoformat(),
            "version": row.version,
            "read": read_row is not None,
        }
        if include_body:
            d["body"] = row.body
        return d
