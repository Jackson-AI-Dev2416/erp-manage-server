import uuid
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.employee_profile import EmployeeProfile
from app.models.screen_capture import ScreenCapture
from app.models.user import User


class ScreenCaptureRepository:
    def insert(self, db: Session, row: ScreenCapture) -> ScreenCapture:
        db.add(row)
        db.flush()
        return row

    def get_by_id(self, db: Session, capture_id: uuid.UUID) -> ScreenCapture | None:
        return db.get(ScreenCapture, capture_id)

    def list_for_user(
        self,
        db: Session,
        user_id: uuid.UUID,
        *,
        before: datetime | None,
        captured_from: datetime | None,
        captured_to_exclusive: datetime | None,
        limit: int,
    ) -> list[ScreenCapture]:
        q = select(ScreenCapture).where(ScreenCapture.user_id == user_id)
        if captured_from is not None:
            q = q.where(ScreenCapture.captured_at >= captured_from)
        if captured_to_exclusive is not None:
            q = q.where(ScreenCapture.captured_at < captured_to_exclusive)
        if before is not None:
            q = q.where(ScreenCapture.captured_at < before)
        q = q.order_by(ScreenCapture.captured_at.desc()).limit(limit)
        return list(db.scalars(q))

    def list_user_summaries(self, db: Session) -> list[tuple[User, datetime | None, int]]:
        """Active accounts that have an employee profile. CLI bootstrap super-admins are excluded."""
        sub = (
            select(
                ScreenCapture.user_id,
                func.max(ScreenCapture.captured_at).label("latest"),
                func.count(ScreenCapture.id).label("cnt"),
            )
            .group_by(ScreenCapture.user_id)
            .subquery()
        )
        q = (
            select(User, sub.c.latest, sub.c.cnt)
            .join(EmployeeProfile, EmployeeProfile.user_id == User.id)
            .outerjoin(sub, User.id == sub.c.user_id)
            .where(User.is_active.is_(True))
            .order_by(EmployeeProfile.display_order.asc(), User.display_name, User.login_id)
        )
        return list(db.execute(q).all())

    def ids_for_user(self, db: Session, user_id: uuid.UUID) -> list[uuid.UUID]:
        q = select(ScreenCapture.id).where(ScreenCapture.user_id == user_id)
        return list(db.scalars(q))

    def delete_by_ids(self, db: Session, ids: list[uuid.UUID]) -> list[ScreenCapture]:
        if not ids:
            return []
        q = select(ScreenCapture).where(ScreenCapture.id.in_(ids))
        rows = list(db.scalars(q))
        db.execute(delete(ScreenCapture).where(ScreenCapture.id.in_(ids)))
        return rows

    def delete_all_for_user(self, db: Session, user_id: uuid.UUID) -> list[ScreenCapture]:
        q = select(ScreenCapture).where(ScreenCapture.user_id == user_id)
        rows = list(db.scalars(q))
        db.execute(delete(ScreenCapture).where(ScreenCapture.user_id == user_id))
        return rows

    def list_expired(self, db: Session, cutoff: datetime, *, limit: int = 500) -> list[ScreenCapture]:
        q = (
            select(ScreenCapture)
            .where(ScreenCapture.captured_at < cutoff)
            .order_by(ScreenCapture.captured_at.asc())
            .limit(limit)
        )
        return list(db.scalars(q))
