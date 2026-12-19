import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session

from app.models.assignment import AssignmentReceiptClaim, ReceiptClaimStatus
from app.models.finance import (
    AllowancePayment,
    CompanyAsset,
    CounterpartyType,
    FinanceAuditEvent,
    FinanceCategory,
    FinanceCounterparty,
    FinanceDirection,
    FinanceTransaction,
    FinanceTransactionRevision,
    FinanceTransactionStatus,
)


class FinanceRepository:
    def get_category_by_code(self, db: Session, code: str) -> FinanceCategory | None:
        return db.scalars(
            select(FinanceCategory).where(FinanceCategory.code == code)
        ).first()

    def get_category(self, db: Session, category_id: uuid.UUID) -> FinanceCategory | None:
        return db.get(FinanceCategory, category_id)

    def list_categories(
        self, db: Session, direction: FinanceDirection | None = None, active_only: bool = True
    ) -> list[FinanceCategory]:
        stmt = select(FinanceCategory)
        if direction is not None:
            stmt = stmt.where(FinanceCategory.direction == direction)
        if active_only:
            stmt = stmt.where(FinanceCategory.is_active.is_(True))
        stmt = stmt.order_by(FinanceCategory.name.asc())
        return list(db.scalars(stmt).all())

    def add_category(self, db: Session, row: FinanceCategory) -> FinanceCategory:
        db.add(row)
        db.flush()
        return row

    def count_transactions_for_category(self, db: Session, category_id: uuid.UUID) -> int:
        stmt = select(func.count()).select_from(FinanceTransaction).where(
            FinanceTransaction.category_id == category_id
        )
        return int(db.scalar(stmt) or 0)

    def delete_category(self, db: Session, row: FinanceCategory) -> None:
        db.delete(row)
        db.flush()

    def get_counterparty(self, db: Session, cp_id: uuid.UUID) -> FinanceCounterparty | None:
        return db.get(FinanceCounterparty, cp_id)

    def list_counterparties(self, db: Session, active_only: bool = True) -> list[FinanceCounterparty]:
        stmt = select(FinanceCounterparty)
        if active_only:
            stmt = stmt.where(FinanceCounterparty.is_active.is_(True))
        stmt = stmt.order_by(FinanceCounterparty.name.asc())
        return list(db.scalars(stmt).all())

    def list_general_counterparties(
        self, db: Session, active_only: bool = False
    ) -> list[FinanceCounterparty]:
        stmt = select(FinanceCounterparty).where(
            FinanceCounterparty.linked_user_id.is_(None),
            FinanceCounterparty.type == CounterpartyType.GENERAL,
        )
        if active_only:
            stmt = stmt.where(FinanceCounterparty.is_active.is_(True))
        stmt = stmt.order_by(
            FinanceCounterparty.sort_order.asc(),
            FinanceCounterparty.name.asc(),
        )
        return list(db.scalars(stmt).all())

    def max_general_sort_order(self, db: Session) -> int:
        value = db.scalar(
            select(func.max(FinanceCounterparty.sort_order)).where(
                FinanceCounterparty.linked_user_id.is_(None),
                FinanceCounterparty.type == CounterpartyType.GENERAL,
            )
        )
        return int(value or 0)

    def get_counterparty_by_user(
        self, db: Session, user_id: uuid.UUID
    ) -> FinanceCounterparty | None:
        return db.scalars(
            select(FinanceCounterparty).where(FinanceCounterparty.linked_user_id == user_id)
        ).first()

    def add_counterparty(self, db: Session, row: FinanceCounterparty) -> FinanceCounterparty:
        db.add(row)
        db.flush()
        return row

    def get_transaction(self, db: Session, tx_id: uuid.UUID) -> FinanceTransaction | None:
        return db.get(FinanceTransaction, tx_id)

    def get_transaction_for_update(
        self, db: Session, tx_id: uuid.UUID
    ) -> FinanceTransaction | None:
        stmt = (
            select(FinanceTransaction)
            .where(FinanceTransaction.id == tx_id)
            .with_for_update()
        )
        return db.scalars(stmt).first()

    def list_revisions(
        self, db: Session, transaction_id: uuid.UUID
    ) -> list[FinanceTransactionRevision]:
        stmt = (
            select(FinanceTransactionRevision)
            .where(FinanceTransactionRevision.transaction_id == transaction_id)
            .order_by(FinanceTransactionRevision.created_at.desc())
        )
        return list(db.scalars(stmt).all())

    def get_transaction_by_claim(
        self, db: Session, claim_id: uuid.UUID
    ) -> FinanceTransaction | None:
        return db.scalars(
            select(FinanceTransaction).where(
                FinanceTransaction.assignment_receipt_claim_id == claim_id
            )
        ).first()

    def add_transaction(self, db: Session, tx: FinanceTransaction) -> FinanceTransaction:
        db.add(tx)
        db.flush()
        return tx

    def add_revision(self, db: Session, rev: FinanceTransactionRevision) -> None:
        db.add(rev)

    def add_audit(self, db: Session, ev: FinanceAuditEvent) -> None:
        db.add(ev)

    def list_audit_for_transaction(
        self, db: Session, transaction_id: uuid.UUID
    ) -> list[FinanceAuditEvent]:
        stmt = (
            select(FinanceAuditEvent)
            .where(FinanceAuditEvent.transaction_id == transaction_id)
            .order_by(FinanceAuditEvent.created_at.desc())
        )
        return list(db.scalars(stmt).all())

    def list_transactions(
        self,
        db: Session,
        *,
        date_from: date | None,
        date_to: date | None,
        direction: FinanceDirection | None,
        category_id: uuid.UUID | None,
        counterparty_id: uuid.UUID | None,
        q: str | None,
        sort: str,
        order: str,
        include_voided: bool,
    ) -> list[FinanceTransaction]:
        stmt: Select[tuple[FinanceTransaction]] = select(FinanceTransaction)
        if not include_voided:
            stmt = stmt.where(FinanceTransaction.status == FinanceTransactionStatus.CONFIRMED)
        if date_from:
            stmt = stmt.where(FinanceTransaction.transaction_date >= date_from)
        if date_to:
            stmt = stmt.where(FinanceTransaction.transaction_date <= date_to)
        if direction:
            stmt = stmt.where(FinanceTransaction.direction == direction)
        if category_id:
            stmt = stmt.where(FinanceTransaction.category_id == category_id)
        if counterparty_id:
            stmt = stmt.where(FinanceTransaction.counterparty_id == counterparty_id)
        if q:
            like = f"%{q}%"
            stmt = stmt.where(
                or_(
                    FinanceTransaction.description.ilike(like),
                    FinanceTransaction.notes.ilike(like),
                )
            )
        sort_col = {
            "transaction_date": FinanceTransaction.transaction_date,
            "total_amount": FinanceTransaction.total_amount,
            "created_at": FinanceTransaction.created_at,
        }.get(sort, FinanceTransaction.transaction_date)
        stmt = stmt.order_by(sort_col.desc() if order == "desc" else sort_col.asc())
        return list(db.scalars(stmt).all())

    def sum_confirmed(
        self,
        db: Session,
        direction: FinanceDirection,
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> Decimal:
        return self.sum_confirmed_usd(db, direction, date_from, date_to)

    def sum_confirmed_usd(
        self,
        db: Session,
        direction: FinanceDirection,
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> Decimal:
        stmt = (
            select(func.coalesce(func.sum(FinanceTransaction.amount_usd), 0))
            .where(FinanceTransaction.direction == direction)
            .where(FinanceTransaction.status == FinanceTransactionStatus.CONFIRMED)
        )
        if date_from:
            stmt = stmt.where(FinanceTransaction.transaction_date >= date_from)
        if date_to:
            stmt = stmt.where(FinanceTransaction.transaction_date <= date_to)
        raw = db.scalar(stmt)
        return Decimal(str(raw)) if raw is not None else Decimal("0")

    def sum_confirmed_rub(
        self,
        db: Session,
        direction: FinanceDirection,
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> Decimal:
        stmt = (
            select(func.coalesce(func.sum(FinanceTransaction.amount_rub), 0))
            .where(FinanceTransaction.direction == direction)
            .where(FinanceTransaction.status == FinanceTransactionStatus.CONFIRMED)
        )
        if date_from:
            stmt = stmt.where(FinanceTransaction.transaction_date >= date_from)
        if date_to:
            stmt = stmt.where(FinanceTransaction.transaction_date <= date_to)
        raw = db.scalar(stmt)
        return Decimal(str(raw)) if raw is not None else Decimal("0")

    def aggregate_by_category(
        self,
        db: Session,
        date_from: date | None,
        date_to: date | None,
    ) -> list[tuple[uuid.UUID, str, FinanceDirection, Decimal]]:
        stmt = (
            select(
                FinanceCategory.id,
                FinanceCategory.name,
                FinanceCategory.direction,
                func.coalesce(func.sum(FinanceTransaction.amount_usd), 0),
            )
            .join(FinanceCategory, FinanceCategory.id == FinanceTransaction.category_id)
            .where(FinanceTransaction.status == FinanceTransactionStatus.CONFIRMED)
            .group_by(FinanceCategory.id, FinanceCategory.name, FinanceCategory.direction)
        )
        if date_from:
            stmt = stmt.where(FinanceTransaction.transaction_date >= date_from)
        if date_to:
            stmt = stmt.where(FinanceTransaction.transaction_date <= date_to)
        return [
            (r[0], r[1], r[2], Decimal(str(r[3])))
            for r in db.execute(stmt).all()
        ]

    def aggregate_by_counterparty(
        self,
        db: Session,
        date_from: date | None,
        date_to: date | None,
    ) -> list[tuple[uuid.UUID, str, Decimal]]:
        stmt = (
            select(
                FinanceCounterparty.id,
                FinanceCounterparty.name,
                func.coalesce(func.sum(FinanceTransaction.amount_usd), 0),
            )
            .join(
                FinanceCounterparty,
                FinanceCounterparty.id == FinanceTransaction.counterparty_id,
            )
            .where(FinanceTransaction.status == FinanceTransactionStatus.CONFIRMED)
            .group_by(FinanceCounterparty.id, FinanceCounterparty.name)
        )
        if date_from:
            stmt = stmt.where(FinanceTransaction.transaction_date >= date_from)
        if date_to:
            stmt = stmt.where(FinanceTransaction.transaction_date <= date_to)
        return [
            (r[0], r[1], Decimal(str(r[2])))
            for r in db.execute(stmt).all()
        ]

    def list_confirmed_claims_without_tx(
        self, db: Session
    ) -> list[AssignmentReceiptClaim]:
        stmt = (
            select(AssignmentReceiptClaim)
            .where(AssignmentReceiptClaim.status == ReceiptClaimStatus.CONFIRMED)
            .outerjoin(
                FinanceTransaction,
                FinanceTransaction.assignment_receipt_claim_id == AssignmentReceiptClaim.id,
            )
            .where(
                or_(
                    FinanceTransaction.id.is_(None),
                    FinanceTransaction.status == FinanceTransactionStatus.VOIDED,
                )
            )
        )
        return list(db.scalars(stmt).all())

    def add_allowance(self, db: Session, row: AllowancePayment) -> AllowancePayment:
        db.add(row)
        db.flush()
        return row

    def add_asset(self, db: Session, row: CompanyAsset) -> CompanyAsset:
        db.add(row)
        db.flush()
        return row

    def list_allowances(self, db: Session) -> list[AllowancePayment]:
        return list(
            db.scalars(
                select(AllowancePayment).order_by(AllowancePayment.paid_at.desc())
            ).all()
        )

    def list_assets(self, db: Session) -> list[CompanyAsset]:
        return list(
            db.scalars(select(CompanyAsset).order_by(CompanyAsset.purchased_at.desc())).all()
        )
