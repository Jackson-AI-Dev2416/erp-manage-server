import uuid
from datetime import datetime

from sqlalchemy import Select, and_, or_, select
from sqlalchemy.orm import Session

from app.models.calendar import (
    CalendarAuditEvent,
    CalendarEvent,
    CalendarEventException,
    CalendarEventParticipant,
    RecurrenceFreq,
)


class CalendarRepository:
    def get_event(self, db: Session, event_id: uuid.UUID) -> CalendarEvent | None:
        return db.get(CalendarEvent, event_id)

    def add_event(self, db: Session, ev: CalendarEvent) -> CalendarEvent:
        db.add(ev)
        db.flush()
        return ev

    def add_participant(self, db: Session, p: CalendarEventParticipant) -> None:
        db.add(p)

    def list_participants(self, db: Session, event_id: uuid.UUID) -> list[CalendarEventParticipant]:
        return list(
            db.scalars(
                select(CalendarEventParticipant).where(CalendarEventParticipant.event_id == event_id)
            ).all()
        )

    def list_exceptions(self, db: Session, series_id: uuid.UUID) -> list[CalendarEventException]:
        return list(
            db.scalars(
                select(CalendarEventException).where(
                    CalendarEventException.series_event_id == series_id
                )
            ).all()
        )

    def add_exception(self, db: Session, ex: CalendarEventException) -> CalendarEventException:
        db.add(ex)
        db.flush()
        return ex

    def add_audit(self, db: Session, ev: CalendarAuditEvent) -> None:
        db.add(ev)

    def list_events_in_range(
        self,
        db: Session,
        range_start: datetime,
        range_end: datetime,
        event_type: str | None,
        q: str | None,
    ) -> list[CalendarEvent]:
        stmt: Select[tuple[CalendarEvent]] = select(CalendarEvent).where(
            CalendarEvent.cancelled_at.is_(None),
            or_(
                and_(
                    CalendarEvent.starts_at <= range_end,
                    CalendarEvent.ends_at >= range_start,
                ),
                CalendarEvent.recurrence_freq != RecurrenceFreq.NONE,
            ),
        )
        if event_type:
            stmt = stmt.where(CalendarEvent.event_type == event_type)
        if q:
            stmt = stmt.where(CalendarEvent.title.ilike(f"%{q}%"))
        return list(db.scalars(stmt).all())

    def get_by_assignment(self, db: Session, assignment_id: uuid.UUID) -> CalendarEvent | None:
        return db.scalars(
            select(CalendarEvent).where(
                CalendarEvent.assignment_id == assignment_id,
                CalendarEvent.cancelled_at.is_(None),
            )
        ).first()
