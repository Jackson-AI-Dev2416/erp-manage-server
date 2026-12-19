import uuid
from datetime import datetime, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.announcement import (
    Announcement,
    AnnouncementRead,
    AnnouncementRevision,
    AnnouncementStatus,
)


class AnnouncementRepository:
    def get(self, db: Session, announcement_id: uuid.UUID) -> Announcement | None:
        return db.get(Announcement, announcement_id)

    def add(self, db: Session, row: Announcement) -> Announcement:
        db.add(row)
        db.flush()
        return row

    def add_revision(self, db: Session, rev: AnnouncementRevision) -> None:
        db.add(rev)

    def list_visible(
        self, db: Session, q: str | None, include_drafts: bool, limit: int
    ) -> list[Announcement]:
        stmt = select(Announcement)
        now = datetime.now(timezone.utc)
        if not include_drafts:
            stmt = stmt.where(
                Announcement.status == AnnouncementStatus.PUBLISHED,
                or_(
                    Announcement.publish_ends_at.is_(None),
                    Announcement.publish_ends_at > now,
                ),
            )
        if q:
            stmt = stmt.where(
                or_(
                    Announcement.title.ilike(f"%{q}%"),
                    Announcement.body.ilike(f"%{q}%"),
                )
            )
        stmt = stmt.order_by(
            Announcement.is_pinned.desc(),
            Announcement.published_at.desc().nullslast(),
            Announcement.updated_at.desc(),
        ).limit(limit)
        return list(db.scalars(stmt).all())

    def mark_read(self, db: Session, announcement_id: uuid.UUID, user_id: uuid.UUID) -> None:
        existing = db.scalars(
            select(AnnouncementRead).where(
                AnnouncementRead.announcement_id == announcement_id,
                AnnouncementRead.user_id == user_id,
            )
        ).first()
        if existing:
            return
        db.add(AnnouncementRead(announcement_id=announcement_id, user_id=user_id))

    def list_revisions(self, db: Session, announcement_id: uuid.UUID) -> list[AnnouncementRevision]:
        return list(
            db.scalars(
                select(AnnouncementRevision)
                .where(AnnouncementRevision.announcement_id == announcement_id)
                .order_by(AnnouncementRevision.revised_at.desc())
            ).all()
        )
