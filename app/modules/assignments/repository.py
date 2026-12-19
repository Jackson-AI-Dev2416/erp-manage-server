import uuid
from decimal import Decimal

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from app.models.assignment import (
    Assignment,
    AssignmentAuditEvent,
    AssignmentOwnerHistory,
    AssignmentReceiptClaim,
    AssignmentStatus,
    AssignmentStatusHistory,
    ReceiptClaimStatus,
)


class AssignmentRepository:
    def get_by_id(self, db: Session, assignment_id: uuid.UUID) -> Assignment | None:
        return db.get(Assignment, assignment_id)

    def create(self, db: Session, assignment: Assignment) -> Assignment:
        db.add(assignment)
        db.flush()
        return assignment

    def list_assignments(
        self,
        db: Session,
        *,
        owner_user_id: uuid.UUID | None = None,
        status: AssignmentStatus | None = None,
        q: str | None = None,
        sort: str = "updated_at",
        order: str = "desc",
    ) -> list[Assignment]:
        stmt: Select[tuple[Assignment]] = select(Assignment)
        if owner_user_id is not None:
            stmt = stmt.where(Assignment.owner_user_id == owner_user_id)
        if status is not None:
            stmt = stmt.where(Assignment.status == status)
        if q:
            like = f"%{q}%"
            stmt = stmt.where(
                or_(Assignment.title.ilike(like), Assignment.description.ilike(like))
            )
        sort_col = {
            "title": Assignment.title,
            "updated_at": Assignment.updated_at,
            "due_date": Assignment.due_date,
            "amount_usd": Assignment.amount_usd,
            "status": Assignment.status,
        }.get(sort, Assignment.updated_at)
        stmt = stmt.order_by(sort_col.desc() if order == "desc" else sort_col.asc())
        return list(db.scalars(stmt).all())

    def count_by_status(
        self, db: Session, owner_user_id: uuid.UUID | None = None
    ) -> dict[str, int]:
        stmt = select(Assignment.status, func.count()).group_by(Assignment.status)
        if owner_user_id is not None:
            stmt = stmt.where(Assignment.owner_user_id == owner_user_id)
        rows = db.execute(stmt).all()
        counts = {"draft": 0, "in_progress": 0, "closed": 0, "total": 0}
        for status, cnt in rows:
            key = status.value if hasattr(status, "value") else str(status)
            counts[key] = int(cnt)
            counts["total"] += int(cnt)
        return counts

    def sum_claims(
        self, db: Session, assignment_id: uuid.UUID, statuses: list[ReceiptClaimStatus]
    ) -> Decimal:
        stmt = (
            select(func.coalesce(func.sum(AssignmentReceiptClaim.amount_usd), 0))
            .where(AssignmentReceiptClaim.assignment_id == assignment_id)
            .where(AssignmentReceiptClaim.status.in_(statuses))
        )
        raw = db.scalar(stmt)
        return Decimal(str(raw)) if raw is not None else Decimal("0")

    def get_claim_by_idempotency(
        self, db: Session, assignment_id: uuid.UUID, idempotency_key: str
    ) -> AssignmentReceiptClaim | None:
        stmt = select(AssignmentReceiptClaim).where(
            AssignmentReceiptClaim.assignment_id == assignment_id,
            AssignmentReceiptClaim.idempotency_key == idempotency_key,
        )
        return db.scalars(stmt).first()

    def get_claim(self, db: Session, claim_id: uuid.UUID) -> AssignmentReceiptClaim | None:
        return db.get(AssignmentReceiptClaim, claim_id)

    def get_claim_for_update(
        self, db: Session, claim_id: uuid.UUID
    ) -> AssignmentReceiptClaim | None:
        stmt = (
            select(AssignmentReceiptClaim)
            .where(AssignmentReceiptClaim.id == claim_id)
            .with_for_update()
        )
        return db.scalars(stmt).first()

    def list_claims(self, db: Session, assignment_id: uuid.UUID) -> list[AssignmentReceiptClaim]:
        stmt = (
            select(AssignmentReceiptClaim)
            .where(AssignmentReceiptClaim.assignment_id == assignment_id)
            .order_by(AssignmentReceiptClaim.claimed_at.asc())
        )
        return list(db.scalars(stmt).all())

    def add_claim(self, db: Session, claim: AssignmentReceiptClaim) -> AssignmentReceiptClaim:
        db.add(claim)
        db.flush()
        return claim

    def add_audit(self, db: Session, event: AssignmentAuditEvent) -> None:
        db.add(event)

    def add_owner_history(self, db: Session, row: AssignmentOwnerHistory) -> None:
        db.add(row)

    def add_status_history(self, db: Session, row: AssignmentStatusHistory) -> None:
        db.add(row)

    def list_audit(self, db: Session, assignment_id: uuid.UUID) -> list[AssignmentAuditEvent]:
        stmt = (
            select(AssignmentAuditEvent)
            .where(AssignmentAuditEvent.assignment_id == assignment_id)
            .order_by(AssignmentAuditEvent.created_at.desc())
            .limit(100)
        )
        return list(db.scalars(stmt).all())

    def list_status_history(
        self, db: Session, assignment_id: uuid.UUID
    ) -> list[AssignmentStatusHistory]:
        stmt = (
            select(AssignmentStatusHistory)
            .where(AssignmentStatusHistory.assignment_id == assignment_id)
            .order_by(AssignmentStatusHistory.created_at.desc())
            .limit(50)
        )
        return list(db.scalars(stmt).all())

    def list_owner_history(
        self, db: Session, assignment_id: uuid.UUID
    ) -> list[AssignmentOwnerHistory]:
        stmt = (
            select(AssignmentOwnerHistory)
            .where(AssignmentOwnerHistory.assignment_id == assignment_id)
            .order_by(AssignmentOwnerHistory.created_at.desc())
            .limit(50)
        )
        return list(db.scalars(stmt).all())
