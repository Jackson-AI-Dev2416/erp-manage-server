import io
import uuid
from datetime import date, datetime, timezone
from decimal import ROUND_DOWN, Decimal

from fastapi import HTTPException, status
from openpyxl import Workbook
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.models.assignment import (
    Assignment,
    AssignmentAuditEvent,
    AssignmentReceiptClaim,
    ReceiptClaimStatus,
)
from app.models.finance import (
    AllowancePayment,
    CompanyAsset,
    CompanyAssetStatus,
    CompanyAssetType,
    CounterpartyType,
    FinanceAuditEvent,
    FinanceCategory,
    FinanceCounterparty,
    FinanceDirection,
    FinanceInputCurrency,
    FinanceTransaction,
    FinanceTransactionRevision,
    FinanceTransactionStatus,
)
from app.modules.finance.money import amounts_from_input, ceil_usd
from app.modules.system.settings import get_default_fx_rub_per_usd, set_default_fx_rub_per_usd
from app.models.employee_profile import EmployeeProfile
from app.models.user import User, UserRole
from app.modules.finance.dates import company_date_from_utc_instant, company_today, month_bounds
from app.modules.finance.repository import FinanceRepository


class FinanceAccessError(HTTPException):
    pass


def _require_super_admin(actor: User) -> None:
    if actor.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Forbidden")


class FinanceService:
    ASSIGNMENT_CATEGORY_CODE = "assignment_receipt"
    ALLOWANCE_CATEGORY_CODE = "allowance"
    ASSET_CATEGORY_CODE = "asset_purchase"
    SHARED_COUNTERPARTY_NAME = "공동"

    def __init__(
        self,
        repository: FinanceRepository | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._repo = repository or FinanceRepository()
        self._settings = settings or get_settings()

    def _audit(
        self,
        db: Session,
        actor: User | None,
        event_type: str,
        detail: str | None,
        ip: str | None,
        transaction_id: uuid.UUID | None = None,
    ) -> None:
        self._repo.add_audit(
            db,
            FinanceAuditEvent(
                actor_user_id=actor.id if actor else None,
                event_type=event_type,
                transaction_id=transaction_id,
                detail=detail,
                ip_address=ip,
            ),
        )

    def get_default_exchange_rate(self, db: Session, actor: User) -> dict:
        _require_super_admin(actor)
        fx = get_default_fx_rub_per_usd(db)
        return {"fx_rub_per_usd": str(fx)}

    def set_default_exchange_rate(
        self, db: Session, actor: User, fx_rub_per_usd: Decimal, ip: str | None
    ) -> dict:
        _require_super_admin(actor)
        set_default_fx_rub_per_usd(db, fx_rub_per_usd)
        self._audit(db, actor, "default_fx_updated", str(fx_rub_per_usd), ip)
        db.commit()
        return {"fx_rub_per_usd": str(fx_rub_per_usd)}

    def _money_from_input(
        self,
        db: Session,
        input_currency: str,
        input_amount: Decimal,
        fx_rub_per_usd: Decimal | None,
    ) -> dict:
        fx = fx_rub_per_usd if fx_rub_per_usd is not None else get_default_fx_rub_per_usd(db)
        _, amount_usd, amount_rub = amounts_from_input(input_currency, input_amount, fx)
        return {
            "input_currency": FinanceInputCurrency(input_currency.lower()),
            "input_amount": input_amount,
            "fx_rub_per_usd": fx,
            "amount_usd": amount_usd,
            "amount_rub": amount_rub,
            "total_amount": amount_usd,
        }

    def _resolve_total(
        self,
        total_amount: Decimal | None,
        unit_price: Decimal | None,
        quantity: Decimal | None,
    ) -> Decimal:
        if unit_price is not None and quantity is not None:
            computed = unit_price * quantity
            if total_amount is not None and total_amount != computed:
                raise HTTPException(
                    status_code=400,
                    detail="total_amount does not match unit_price * quantity",
                )
            return computed
        if total_amount is None or total_amount <= Decimal("0"):
            raise HTTPException(status_code=400, detail="Amount must be positive")
        return total_amount

    def _tx_snapshot(self, tx: FinanceTransaction) -> dict:
        return {
            "transaction_date": tx.transaction_date.isoformat(),
            "direction": tx.direction.value,
            "category_id": str(tx.category_id),
            "counterparty_id": str(tx.counterparty_id) if tx.counterparty_id else None,
            "indicator": tx.indicator,
            "unit_price": str(tx.unit_price) if tx.unit_price is not None else None,
            "quantity": str(tx.quantity) if tx.quantity is not None else None,
            "total_amount": str(tx.total_amount),
            "input_currency": tx.input_currency.value,
            "input_amount": str(tx.input_amount),
            "fx_rub_per_usd": str(tx.fx_rub_per_usd),
            "amount_usd": str(tx.amount_usd),
            "amount_rub": str(tx.amount_rub),
            "description": tx.description,
            "notes": tx.notes,
            "status": tx.status.value,
        }

    def _to_tx_dict(self, tx: FinanceTransaction) -> dict:
        linked = tx.assignment_receipt_claim_id is not None
        return {
            "id": str(tx.id),
            "transaction_date": tx.transaction_date,
            "direction": tx.direction.value,
            "category_id": str(tx.category_id),
            "counterparty_id": str(tx.counterparty_id) if tx.counterparty_id else None,
            "indicator": tx.indicator,
            "unit_price": str(tx.unit_price) if tx.unit_price is not None else None,
            "quantity": str(tx.quantity) if tx.quantity is not None else None,
            "total_amount": str(tx.total_amount),
            "input_currency": tx.input_currency.value,
            "input_amount": str(tx.input_amount),
            "fx_rub_per_usd": str(tx.fx_rub_per_usd),
            "amount_usd": str(tx.amount_usd),
            "amount_rub": str(tx.amount_rub),
            "description": tx.description,
            "notes": tx.notes,
            "purchase_place": tx.purchase_place,
            "status": tx.status.value,
            "assignment_receipt_claim_id": (
                str(tx.assignment_receipt_claim_id) if tx.assignment_receipt_claim_id else None
            ),
            "asset_id": str(tx.asset_id) if tx.asset_id else None,
            "created_at": tx.created_at,
            "updated_at": tx.updated_at,
            "is_receipt_linked": linked,
            "revision_allowed": not linked and tx.status == FinanceTransactionStatus.CONFIRMED,
            "void_requires_receipt_sync": linked and tx.status == FinanceTransactionStatus.CONFIRMED,
        }

    def _validate_category_direction(
        self, category: FinanceCategory, direction: FinanceDirection
    ) -> None:
        if category.direction != direction:
            raise HTTPException(status_code=400, detail="Category direction mismatch")

    def create_manual_transaction(
        self,
        db: Session,
        actor: User,
        *,
        direction: FinanceDirection,
        category_id: uuid.UUID,
        counterparty_id: uuid.UUID | None,
        transaction_date: date,
        total_amount: Decimal | None,
        unit_price: Decimal | None,
        quantity: Decimal | None,
        input_currency: str,
        input_amount: Decimal | None,
        fx_rub_per_usd: Decimal | None,
        indicator: str | None,
        description: str | None,
        notes: str | None,
        purchase_place: str | None,
        confirm_immediately: bool,
        ip: str | None,
    ) -> dict:
        _require_super_admin(actor)
        cur = input_currency.lower()
        if input_amount is not None:
            money = self._money_from_input(db, cur, input_amount, fx_rub_per_usd)
        else:
            amount = self._resolve_total(total_amount, unit_price, quantity)
            money = self._money_from_input(db, cur, amount, fx_rub_per_usd)
        cat = self._repo.get_category(db, category_id)
        if cat is None or not cat.is_active:
            raise HTTPException(status_code=400, detail="Invalid category")
        self._validate_category_direction(cat, direction)
        cp = None
        if counterparty_id:
            cp = self._repo.get_counterparty(db, counterparty_id)
            if cp is None or not cp.is_active:
                raise HTTPException(status_code=400, detail="Invalid counterparty")
        tx_status = (
            FinanceTransactionStatus.CONFIRMED
            if confirm_immediately
            else FinanceTransactionStatus.PENDING_CONFIRM
        )
        if direction == FinanceDirection.OUT and self._is_shared_counterparty(cp):
            return self._create_shared_expense_transactions(
                db,
                actor,
                category_id=category_id,
                transaction_date=transaction_date,
                money=money,
                indicator=indicator,
                notes=notes,
                purchase_place=purchase_place,
                tx_status=tx_status,
                ip=ip,
            )
        tx = self._add_manual_transaction_row(
            db,
            actor=actor,
            direction=direction,
            category_id=category_id,
            counterparty_id=counterparty_id,
            transaction_date=transaction_date,
            money=money,
            indicator=indicator,
            unit_price=unit_price,
            quantity=quantity,
            description=description,
            notes=notes,
            purchase_place=purchase_place,
            tx_status=tx_status,
            ip=ip,
        )
        db.commit()
        db.refresh(tx)
        return self._to_tx_dict(tx)

    @staticmethod
    def _is_shared_counterparty(cp: FinanceCounterparty | None) -> bool:
        if cp is None or cp.linked_user_id is not None:
            return False
        return (cp.name or "").strip() == FinanceService.SHARED_COUNTERPARTY_NAME

    @staticmethod
    def _split_amount(total: Decimal, count: int, quantum: Decimal) -> list[Decimal]:
        share = (total / Decimal(count)).quantize(quantum, rounding=ROUND_DOWN)
        parts = [share] * (count - 1)
        parts.append(total - share * (count - 1))
        if any(part <= 0 for part in parts):
            raise HTTPException(
                status_code=400,
                detail="Amount is too small to split among employees",
            )
        return parts

    def _employee_split_targets(self, db: Session) -> list[FinanceCounterparty]:
        self._sync_employee_counterparties(db)
        rows = self._repo.list_counterparties(db, active_only=True)
        employees = [row for row in rows if row.linked_user_id is not None]
        if not employees:
            raise HTTPException(
                status_code=400,
                detail="No registered employees to split among",
            )
        return self._sort_counterparties_for_select(db, employees)

    def _add_manual_transaction_row(
        self,
        db: Session,
        *,
        actor: User,
        direction: FinanceDirection,
        category_id: uuid.UUID,
        counterparty_id: uuid.UUID | None,
        transaction_date: date,
        money: dict,
        indicator: str | None,
        unit_price: Decimal | None,
        quantity: Decimal | None,
        description: str | None,
        notes: str | None,
        purchase_place: str | None,
        tx_status: FinanceTransactionStatus,
        ip: str | None,
    ) -> FinanceTransaction:
        tx = FinanceTransaction(
            transaction_date=transaction_date,
            direction=direction,
            category_id=category_id,
            counterparty_id=counterparty_id,
            indicator=indicator,
            unit_price=unit_price,
            quantity=quantity,
            total_amount=money["total_amount"],
            input_currency=money["input_currency"],
            input_amount=money["input_amount"],
            fx_rub_per_usd=money["fx_rub_per_usd"],
            amount_usd=money["amount_usd"],
            amount_rub=money["amount_rub"],
            description=description,
            notes=notes,
            purchase_place=purchase_place,
            status=tx_status,
            created_by_user_id=actor.id,
        )
        self._repo.add_transaction(db, tx)
        self._audit(db, actor, "transaction_created", direction.value, ip, tx.id)
        return tx

    def _create_shared_expense_transactions(
        self,
        db: Session,
        actor: User,
        *,
        category_id: uuid.UUID,
        transaction_date: date,
        money: dict,
        indicator: str | None,
        notes: str | None,
        purchase_place: str | None,
        tx_status: FinanceTransactionStatus,
        ip: str | None,
    ) -> dict:
        targets = self._employee_split_targets(db)
        n = len(targets)
        usd_parts = self._split_amount(money["amount_usd"], n, Decimal("0.01"))
        rub_parts = self._split_amount(money["amount_rub"], n, Decimal("1"))
        input_parts = (
            usd_parts
            if money["input_currency"] == FinanceInputCurrency.USD
            else rub_parts
        )
        first: FinanceTransaction | None = None
        for i, target in enumerate(targets):
            share_money = {
                "total_amount": usd_parts[i],
                "input_currency": money["input_currency"],
                "input_amount": input_parts[i],
                "fx_rub_per_usd": money["fx_rub_per_usd"],
                "amount_usd": usd_parts[i],
                "amount_rub": rub_parts[i],
            }
            tx = self._add_manual_transaction_row(
                db,
                actor=actor,
                direction=FinanceDirection.OUT,
                category_id=category_id,
                counterparty_id=target.id,
                transaction_date=transaction_date,
                money=share_money,
                indicator=indicator,
                unit_price=None,
                quantity=None,
                description=None,
                notes=notes,
                purchase_place=purchase_place,
                tx_status=tx_status,
                ip=ip,
            )
            if first is None:
                first = tx
        db.commit()
        assert first is not None
        db.refresh(first)
        return self._to_tx_dict(first)

    def confirm_transaction(
        self,
        db: Session,
        actor: User,
        tx_id: uuid.UUID,
        ip: str | None,
    ) -> dict:
        _require_super_admin(actor)
        tx = self._repo.get_transaction_for_update(db, tx_id)
        if tx is None:
            raise HTTPException(status_code=404, detail="Transaction not found")
        if tx.status != FinanceTransactionStatus.PENDING_CONFIRM:
            raise HTTPException(status_code=400, detail="Transaction is not pending confirmation")
        tx.status = FinanceTransactionStatus.CONFIRMED
        self._audit(db, actor, "transaction_confirmed", None, ip, tx.id)
        db.commit()
        db.refresh(tx)
        return self._to_tx_dict(tx)

    def revise_transaction(
        self,
        db: Session,
        actor: User,
        tx_id: uuid.UUID,
        updates: dict,
        fields_set: set[str],
        reason: str | None,
        ip: str | None,
    ) -> dict:
        _require_super_admin(actor)
        tx = self._repo.get_transaction(db, tx_id)
        if tx is None:
            raise HTTPException(status_code=404, detail="Transaction not found")
        if tx.status != FinanceTransactionStatus.CONFIRMED:
            raise HTTPException(status_code=400, detail="Only confirmed transactions can be revised")
        if tx.assignment_receipt_claim_id is not None:
            raise HTTPException(
                status_code=400,
                detail="Linked receipt transactions cannot be revised; use void and manual correction",
            )
        before = self._tx_snapshot(tx)
        if "transaction_date" in fields_set and updates.get("transaction_date"):
            tx.transaction_date = updates["transaction_date"]
        if "input_currency" in fields_set or "input_amount" in fields_set or "fx_rub_per_usd" in fields_set:
            cur = updates.get("input_currency") or tx.input_currency.value
            raw_amt = updates.get("input_amount")
            inp = Decimal(str(raw_amt)) if raw_amt is not None else tx.input_amount
            fx_raw = updates.get("fx_rub_per_usd")
            fx = Decimal(str(fx_raw)) if fx_raw is not None else tx.fx_rub_per_usd
            money = self._money_from_input(db, cur, inp, fx)
            tx.input_currency = money["input_currency"]
            tx.input_amount = money["input_amount"]
            tx.fx_rub_per_usd = money["fx_rub_per_usd"]
            tx.amount_usd = money["amount_usd"]
            tx.amount_rub = money["amount_rub"]
            tx.total_amount = money["total_amount"]
        elif "total_amount" in fields_set and updates.get("total_amount") is not None:
            amt = Decimal(str(updates["total_amount"]))
            money = self._money_from_input(db, "usd", amt, tx.fx_rub_per_usd)
            tx.total_amount = money["total_amount"]
            tx.amount_usd = money["amount_usd"]
            tx.amount_rub = money["amount_rub"]
            tx.input_currency = money["input_currency"]
            tx.input_amount = money["input_amount"]
        if "description" in fields_set:
            tx.description = updates.get("description")
        if "notes" in fields_set:
            tx.notes = updates.get("notes")
        if "purchase_place" in fields_set:
            tx.purchase_place = updates.get("purchase_place")
        if "category_id" in fields_set and updates.get("category_id"):
            cat_id = uuid.UUID(updates["category_id"])
            cat = self._repo.get_category(db, cat_id)
            if cat is None or not cat.is_active:
                raise HTTPException(status_code=400, detail="Invalid category")
            self._validate_category_direction(cat, tx.direction)
            tx.category_id = cat_id
        if "counterparty_id" in fields_set:
            cp_raw = updates.get("counterparty_id")
            if cp_raw:
                cp = self._repo.get_counterparty(db, uuid.UUID(cp_raw))
                if cp is None or not cp.is_active:
                    raise HTTPException(status_code=400, detail="Invalid counterparty")
                tx.counterparty_id = cp.id
            else:
                tx.counterparty_id = None
        after = self._tx_snapshot(tx)
        self._repo.add_revision(
            db,
            FinanceTransactionRevision(
                transaction_id=tx.id,
                actor_user_id=actor.id,
                reason=reason,
                before_snapshot=before,
                after_snapshot=after,
            ),
        )
        self._audit(db, actor, "transaction_revised", reason, ip, tx.id)
        db.commit()
        db.refresh(tx)
        return self._to_tx_dict(tx)

    def void_transaction(
        self,
        db: Session,
        actor: User,
        tx_id: uuid.UUID,
        void_reason: str | None,
        sync_receipt_claim: bool,
        ip: str | None,
    ) -> dict:
        _require_super_admin(actor)
        if not void_reason or not void_reason.strip():
            raise HTTPException(status_code=400, detail="void_reason is required")
        tx = self._repo.get_transaction_for_update(db, tx_id)
        if tx is None:
            raise HTTPException(status_code=404, detail="Transaction not found")
        if tx.status == FinanceTransactionStatus.VOIDED:
            raise HTTPException(status_code=400, detail="Already voided")
        if tx.assignment_receipt_claim_id is not None:
            if not sync_receipt_claim:
                raise HTTPException(
                    status_code=400,
                    detail="Linked receipt transaction void requires sync_receipt_claim=true",
                )
            claim = db.get(AssignmentReceiptClaim, tx.assignment_receipt_claim_id)
            if claim is None:
                raise HTTPException(status_code=409, detail="Linked receipt claim not found")
            if claim.status != ReceiptClaimStatus.CONFIRMED:
                raise HTTPException(
                    status_code=409,
                    detail="Linked receipt claim is not confirmed",
                )
            claim.status = ReceiptClaimStatus.PENDING  # pending_confirmation
            claim.confirmed_at = None
            claim.confirmed_by_user_id = None
            db.add(
                AssignmentAuditEvent(
                    assignment_id=claim.assignment_id,
                    actor_user_id=actor.id,
                    event_type="receipt_reopened_on_finance_void",
                    detail=void_reason[:512],
                    ip_address=ip,
                )
            )
            tx.assignment_receipt_claim_id = None
        tx.status = FinanceTransactionStatus.VOIDED
        tx.voided_at = datetime.now(timezone.utc)
        tx.void_reason = void_reason.strip()
        self._audit(db, actor, "transaction_voided", void_reason, ip, tx.id)
        db.commit()
        db.refresh(tx)
        return self._to_tx_dict(tx)

    def create_income_for_receipt_claim(
        self,
        db: Session,
        actor: User,
        claim: AssignmentReceiptClaim,
        assignment: Assignment,
        ip: str | None,
    ) -> FinanceTransaction:
        """Creates finance tx for a confirmed claim. Does not commit. Idempotent if tx exists."""
        lock_key = claim.id.int % (2**31 - 1)
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": lock_key})
        existing = self._repo.get_transaction_by_claim(db, claim.id)
        if existing is not None:
            if existing.amount_usd != claim.amount_usd:
                raise HTTPException(
                    status_code=409,
                    detail="Receipt claim amount does not match existing finance transaction",
                )
            if existing.status != FinanceTransactionStatus.CONFIRMED:
                raise HTTPException(
                    status_code=409,
                    detail="Existing finance transaction is not confirmed",
                )
            return existing
        cat = self._repo.get_category_by_code(db, self.ASSIGNMENT_CATEGORY_CODE)
        if cat is None:
            raise HTTPException(status_code=500, detail="Assignment receipt category missing")
        tx_date = company_date_from_utc_instant(
            claim.confirmed_at or claim.claimed_at, self._settings.company_timezone
        )
        desc = f"과제 수금: {assignment.title}"
        tx = FinanceTransaction(
            transaction_date=tx_date,
            direction=FinanceDirection.IN,
            category_id=cat.id,
            counterparty_id=None,
            indicator="assignment_receipt",
            unit_price=claim.amount_usd,
            quantity=Decimal("1"),
            total_amount=claim.amount_usd,
            input_currency=claim.input_currency,
            input_amount=claim.input_amount,
            fx_rub_per_usd=claim.fx_rub_per_usd,
            amount_usd=claim.amount_usd,
            amount_rub=claim.amount_rub,
            description=desc,
            notes=claim.note,
            status=FinanceTransactionStatus.CONFIRMED,
            assignment_receipt_claim_id=claim.id,
            created_by_user_id=actor.id,
        )
        self._repo.add_transaction(db, tx)
        self._audit(
            db,
            actor,
            "receipt_claim_finance_created",
            str(claim.id),
            ip,
            tx.id,
        )
        return tx

    def confirm_receipt_claim_with_finance(
        self,
        db: Session,
        actor: User,
        claim: AssignmentReceiptClaim,
        assignment: Assignment,
        ip: str | None,
    ) -> tuple[AssignmentReceiptClaim, FinanceTransaction]:
        """Atomic: confirm claim + create finance income. Caller commits."""
        _require_super_admin(actor)
        if claim.status == ReceiptClaimStatus.CONFIRMED:
            tx = self._repo.get_transaction_by_claim(db, claim.id)
            if tx is None:
                raise HTTPException(
                    status_code=409,
                    detail="Confirmed claim missing finance transaction",
                )
            if tx.amount_usd != claim.amount_usd:
                raise HTTPException(
                    status_code=409,
                    detail="Confirmed claim amount mismatch with finance transaction",
                )
            return claim, tx
        if claim.status != ReceiptClaimStatus.PENDING:
            raise HTTPException(status_code=400, detail="Claim is not pending")
        claim.status = ReceiptClaimStatus.CONFIRMED
        claim.confirmed_at = datetime.now(timezone.utc)
        claim.confirmed_by_user_id = actor.id
        tx = self.create_income_for_receipt_claim(db, actor, claim, assignment, ip)
        return claim, tx

    def backfill_confirmed_receipt_claims(
        self,
        db: Session,
        actor: User,
        ip: str | None,
    ) -> dict:
        _require_super_admin(actor)
        from app.modules.assignments.repository import AssignmentRepository

        assign_repo = AssignmentRepository()
        created = 0
        skipped = 0
        errors: list[dict] = []
        claims = self._repo.list_confirmed_claims_without_tx(db)
        for claim in claims:
            assignment = assign_repo.get_by_id(db, claim.assignment_id)
            if assignment is None:
                errors.append(
                    {"claim_id": str(claim.id), "error": "assignment_not_found"}
                )
                continue
            existing = self._repo.get_transaction_by_claim(db, claim.id)
            if existing:
                if existing.amount_usd != claim.amount_usd:
                    errors.append(
                        {
                            "claim_id": str(claim.id),
                            "error": "amount_mismatch",
                            "claim_amount": str(claim.amount_usd),
                            "tx_amount": str(existing.total_amount),
                        }
                    )
                else:
                    skipped += 1
                continue
            existing = self._repo.get_transaction_by_claim(db, claim.id)
            if existing is not None and existing.status == FinanceTransactionStatus.CONFIRMED:
                if existing.amount_usd != claim.amount_usd:
                    errors.append(
                        {
                            "claim_id": str(claim.id),
                            "error": "amount_mismatch",
                            "claim_amount": str(claim.amount_usd),
                            "tx_amount": str(existing.total_amount),
                        }
                    )
                else:
                    skipped += 1
                continue
            nested = db.begin_nested()
            try:
                self.create_income_for_receipt_claim(db, actor, claim, assignment, ip)
                nested.commit()
                created += 1
            except IntegrityError:
                nested.rollback()
                skipped += 1
            except HTTPException as exc:
                nested.rollback()
                errors.append({"claim_id": str(claim.id), "error": exc.detail})
        self._audit(
            db,
            actor,
            "backfill_receipt_claims",
            f"created={created},skipped={skipped},errors={len(errors)}",
            ip,
        )
        db.commit()
        return {"created": created, "skipped": skipped, "errors": errors}

    def summary(
        self,
        db: Session,
        actor: User,
        year: int | None,
        month: int | None,
    ) -> dict:
        _require_super_admin(actor)
        if year is None:
            year = company_today(self._settings.company_timezone).year
        if month:
            d_from, d_to = month_bounds(year, month)
        else:
            d_from, d_to = date(year, 1, 1), date(year, 12, 31)
        income_usd = self._repo.sum_confirmed_usd(db, FinanceDirection.IN, d_from, d_to)
        expense_usd = self._repo.sum_confirmed_usd(db, FinanceDirection.OUT, d_from, d_to)
        income_rub = self._repo.sum_confirmed_rub(db, FinanceDirection.IN, d_from, d_to)
        expense_rub = self._repo.sum_confirmed_rub(db, FinanceDirection.OUT, d_from, d_to)
        balance_usd = self._repo.sum_confirmed_usd(
            db, FinanceDirection.IN
        ) - self._repo.sum_confirmed_usd(db, FinanceDirection.OUT)
        balance_rub = self._repo.sum_confirmed_rub(
            db, FinanceDirection.IN
        ) - self._repo.sum_confirmed_rub(db, FinanceDirection.OUT)
        return {
            "year": year,
            "month": month,
            "period_income": str(income_usd),
            "period_expense": str(expense_usd),
            "period_net": str(income_usd - expense_usd),
            "cumulative_balance": str(balance_usd),
            "period_income_usd": str(income_usd),
            "period_expense_usd": str(expense_usd),
            "period_net_usd": str(income_usd - expense_usd),
            "cumulative_balance_usd": str(balance_usd),
            "period_income_rub": str(income_rub),
            "period_expense_rub": str(expense_rub),
            "period_net_rub": str(income_rub - expense_rub),
            "cumulative_balance_rub": str(balance_rub),
        }

    def monthly_ledger(self, db: Session, actor: User, year: int) -> list[dict]:
        _require_super_admin(actor)
        out: list[dict] = []
        for month in range(1, 13):
            d_from, d_to = month_bounds(year, month)
            inc = self._repo.sum_confirmed_usd(db, FinanceDirection.IN, d_from, d_to)
            exp = self._repo.sum_confirmed_usd(db, FinanceDirection.OUT, d_from, d_to)
            inc_r = self._repo.sum_confirmed_rub(db, FinanceDirection.IN, d_from, d_to)
            exp_r = self._repo.sum_confirmed_rub(db, FinanceDirection.OUT, d_from, d_to)
            out.append(
                {
                    "month": month,
                    "income": str(inc),
                    "expense": str(exp),
                    "net": str(inc - exp),
                    "income_usd": str(inc),
                    "expense_usd": str(exp),
                    "net_usd": str(inc - exp),
                    "income_rub": str(inc_r),
                    "expense_rub": str(exp_r),
                    "net_rub": str(inc_r - exp_r),
                }
            )
        return out

    def list_transactions(
        self,
        db: Session,
        actor: User,
        **filters,
    ) -> list[dict]:
        _require_super_admin(actor)
        rows = self._repo.list_transactions(db, **filters)
        return [self._to_tx_dict(r) for r in rows]

    def get_transaction(self, db: Session, actor: User, tx_id: uuid.UUID) -> dict:
        _require_super_admin(actor)
        tx = self._repo.get_transaction(db, tx_id)
        if tx is None:
            raise HTTPException(status_code=404, detail="Transaction not found")
        return self._to_tx_dict(tx)

    def get_transaction_detail(self, db: Session, actor: User, tx_id: uuid.UUID) -> dict:
        _require_super_admin(actor)
        tx = self._repo.get_transaction(db, tx_id)
        if tx is None:
            raise HTTPException(status_code=404, detail="Transaction not found")
        revisions = [
            {
                "id": str(r.id),
                "reason": r.reason,
                "before_snapshot": r.before_snapshot,
                "after_snapshot": r.after_snapshot,
                "created_at": r.created_at,
            }
            for r in self._repo.list_revisions(db, tx_id)
        ]
        audits = self._repo.list_audit_for_transaction(db, tx_id)
        return {
            **self._to_tx_dict(tx),
            "revisions": revisions,
            "audit_events": [
                {
                    "id": str(a.id),
                    "event_type": a.event_type,
                    "detail": a.detail,
                    "created_at": a.created_at,
                }
                for a in audits
            ],
        }

    def receipt_integrity_report(self, db: Session, actor: User) -> dict:
        _require_super_admin(actor)
        issues: list[dict] = []
        from sqlalchemy import select

        stmt = select(AssignmentReceiptClaim).where(
            AssignmentReceiptClaim.status == ReceiptClaimStatus.CONFIRMED
        )
        claims = list(db.scalars(stmt).all())
        for claim in claims:
            tx = self._repo.get_transaction_by_claim(db, claim.id)
            if tx is None:
                issues.append(
                    {
                        "type": "confirmed_claim_missing_finance_tx",
                        "claim_id": str(claim.id),
                        "claim_amount": str(claim.amount_usd),
                    }
                )
                continue
            if tx.amount_usd != claim.amount_usd:
                issues.append(
                    {
                        "type": "amount_mismatch",
                        "claim_id": str(claim.id),
                        "claim_amount": str(claim.amount_usd),
                        "transaction_id": str(tx.id),
                        "transaction_amount": str(tx.total_amount),
                    }
                )
            if tx.status == FinanceTransactionStatus.VOIDED:
                issues.append(
                    {
                        "type": "confirmed_claim_with_voided_finance_tx",
                        "claim_id": str(claim.id),
                        "transaction_id": str(tx.id),
                    }
                )
        return {"issue_count": len(issues), "issues": issues}

    def list_categories(self, db: Session, actor: User, direction: str | None) -> list[dict]:
        _require_super_admin(actor)
        d = FinanceDirection(direction) if direction else None
        rows = self._repo.list_categories(db, d, active_only=False)
        return [
            {
                "id": str(c.id),
                "direction": c.direction.value,
                "code": c.code,
                "name": c.name,
                "is_active": c.is_active,
            }
            for c in rows
        ]

    def _next_category_code(self, db: Session, direction: FinanceDirection) -> str:
        rows = self._repo.list_categories(db, direction, active_only=False)
        nums: list[int] = []
        for c in rows:
            if c.code.isdigit():
                nums.append(int(c.code))
        return str((max(nums) if nums else 0) + 1)

    def upsert_category(
        self,
        db: Session,
        actor: User,
        category_id: uuid.UUID | None,
        data: dict,
        ip: str | None,
    ) -> dict:
        _require_super_admin(actor)
        if category_id:
            row = self._repo.get_category(db, category_id)
            if row is None:
                raise HTTPException(status_code=404, detail="Category not found")
            if "name" in data and data["name"]:
                row.name = data["name"]
            if "is_active" in data and data["is_active"] is not None:
                row.is_active = bool(data["is_active"])
        else:
            direction = FinanceDirection(data["direction"])
            raw_code = data.get("code")
            if raw_code:
                code = str(raw_code).strip()
            else:
                code = self._next_category_code(db, direction)
            row = FinanceCategory(
                direction=direction,
                code=code,
                name=data["name"],
                is_active=True,
            )
            self._repo.add_category(db, row)
        self._audit(db, actor, "category_saved", row.code, ip)
        db.commit()
        db.refresh(row)
        return {
            "id": str(row.id),
            "direction": row.direction.value,
            "code": row.code,
            "name": row.name,
            "is_active": row.is_active,
        }

    def _sync_employee_counterparties(self, db: Session) -> None:
        users = list(
            db.scalars(
                select(User)
                .join(EmployeeProfile, EmployeeProfile.user_id == User.id)
                .where(User.is_active.is_(True))
                .order_by(User.display_name, User.login_id)
            ).all()
        )
        for user in users:
            label = (user.display_name or user.login_id or "").strip() or user.login_id
            row = self._repo.get_counterparty_by_user(db, user.id)
            if row is None:
                row = FinanceCounterparty(
                    name=label,
                    type=CounterpartyType.EMPLOYEE,
                    linked_user_id=user.id,
                    is_active=True,
                )
                self._repo.add_counterparty(db, row)
            elif row.name != label:
                row.name = label
            elif not row.is_active:
                row.is_active = True
        active_ids = {user.id for user in users}
        linked = list(
            db.scalars(
                select(FinanceCounterparty).where(
                    FinanceCounterparty.linked_user_id.is_not(None),
                    FinanceCounterparty.is_active.is_(True),
                )
            ).all()
        )
        for cp in linked:
            if cp.linked_user_id not in active_ids:
                cp.is_active = False
        db.flush()

    def _counterparty_dict(self, c: FinanceCounterparty) -> dict:
        return {
            "id": str(c.id),
            "name": c.name,
            "type": c.type.value,
            "linked_user_id": str(c.linked_user_id) if c.linked_user_id else None,
            "is_active": c.is_active,
            "notes": c.notes,
            "is_employee": c.linked_user_id is not None,
            "sort_order": c.sort_order,
        }

    def _sort_counterparties_for_select(
        self, db: Session, rows: list[FinanceCounterparty]
    ) -> list[FinanceCounterparty]:
        generals = [c for c in rows if c.linked_user_id is None]
        generals.sort(key=lambda c: (c.sort_order, c.name.casefold()))
        employees = [c for c in rows if c.linked_user_id is not None]
        if employees:
            user_ids = [c.linked_user_id for c in employees if c.linked_user_id]
            order_rows = db.execute(
                select(EmployeeProfile.user_id, EmployeeProfile.display_order).where(
                    EmployeeProfile.user_id.in_(user_ids)
                )
            ).all()
            order_by_user = {uid: order for uid, order in order_rows}
            employees.sort(
                key=lambda c: (
                    order_by_user.get(c.linked_user_id, 10**9),
                    c.name.casefold(),
                )
            )
        return generals + employees

    def list_counterparties(
        self, db: Session, actor: User, general_only: bool = False
    ) -> list[dict]:
        _require_super_admin(actor)
        self._sync_employee_counterparties(db)
        db.commit()
        if general_only:
            rows = self._repo.list_general_counterparties(db, active_only=False)
        else:
            all_rows = self._repo.list_counterparties(db, active_only=False)
            rows = self._sort_counterparties_for_select(db, all_rows)
        return [self._counterparty_dict(c) for c in rows]

    def reorder_counterparties(
        self,
        db: Session,
        actor: User,
        ordered_ids: list[uuid.UUID],
        ip: str | None,
    ) -> list[dict]:
        _require_super_admin(actor)
        rows = self._repo.list_general_counterparties(db, active_only=False)
        by_id = {c.id: c for c in rows}
        if set(ordered_ids) != set(by_id.keys()):
            raise HTTPException(status_code=400, detail="Invalid counterparty order")
        for i, cp_id in enumerate(ordered_ids, start=1):
            by_id[cp_id].sort_order = i
        self._audit(db, actor, "counterparties_reordered", f"{len(ordered_ids)}", ip)
        db.commit()
        rows = self._repo.list_general_counterparties(db, active_only=False)
        return [self._counterparty_dict(c) for c in rows]

    def create_counterparty(
        self,
        db: Session,
        actor: User,
        data: dict,
        ip: str | None,
    ) -> dict:
        _require_super_admin(actor)
        if data.get("linked_user_id"):
            raise HTTPException(status_code=400, detail="Cannot link users manually")
        cp_type = CounterpartyType(data.get("type", "general"))
        if cp_type != CounterpartyType.GENERAL:
            raise HTTPException(status_code=400, detail="Only general counterparties can be added")
        row = FinanceCounterparty(
            name=data["name"],
            type=CounterpartyType.GENERAL,
            linked_user_id=None,
            notes=data.get("notes"),
            is_active=True,
            sort_order=self._repo.max_general_sort_order(db) + 1,
        )
        self._repo.add_counterparty(db, row)
        self._audit(db, actor, "counterparty_created", row.name, ip)
        db.commit()
        db.refresh(row)
        return self._counterparty_dict(row)

    def update_counterparty(
        self,
        db: Session,
        actor: User,
        counterparty_id: uuid.UUID,
        data: dict,
        ip: str | None,
    ) -> dict:
        _require_super_admin(actor)
        row = self._repo.get_counterparty(db, counterparty_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Counterparty not found")
        if row.linked_user_id is not None:
            raise HTTPException(status_code=400, detail="Employee counterparties are read-only")
        if "name" in data and data["name"]:
            row.name = data["name"]
        if "notes" in data:
            row.notes = data["notes"]
        if "is_active" in data and data["is_active"] is not None:
            row.is_active = bool(data["is_active"])
        self._audit(db, actor, "counterparty_updated", row.name, ip)
        db.commit()
        db.refresh(row)
        return self._counterparty_dict(row)

    def bulk_deactivate_counterparties(
        self,
        db: Session,
        actor: User,
        ids: list[uuid.UUID],
        ip: str | None,
    ) -> dict:
        _require_super_admin(actor)
        deactivated = 0
        skipped = 0
        for cp_id in ids:
            row = self._repo.get_counterparty(db, cp_id)
            if row is None or row.linked_user_id is not None:
                skipped += 1
                continue
            if row.is_active:
                row.is_active = False
                deactivated += 1
        self._audit(db, actor, "counterparties_bulk_deactivated", str(deactivated), ip)
        db.commit()
        return {"deactivated": deactivated, "skipped": skipped}

    def delete_category(
        self,
        db: Session,
        actor: User,
        category_id: uuid.UUID,
        ip: str | None,
    ) -> dict:
        _require_super_admin(actor)
        row = self._repo.get_category(db, category_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Category not found")
        used = self._repo.count_transactions_for_category(db, category_id)
        if used > 0:
            raise HTTPException(
                status_code=400,
                detail="Category has transactions; deactivate instead of delete",
            )
        code = row.code
        self._repo.delete_category(db, row)
        self._audit(db, actor, "category_deleted", code, ip)
        db.commit()
        return {"deleted": True}

    def bulk_deactivate_categories(
        self,
        db: Session,
        actor: User,
        ids: list[uuid.UUID],
        ip: str | None,
    ) -> dict:
        _require_super_admin(actor)
        deactivated = 0
        for cat_id in ids:
            row = self._repo.get_category(db, cat_id)
            if row is None:
                continue
            if row.is_active:
                row.is_active = False
                deactivated += 1
        self._audit(db, actor, "categories_bulk_deactivated", str(deactivated), ip)
        db.commit()
        return {"deactivated": deactivated}

    def create_allowance_payment(
        self,
        db: Session,
        actor: User,
        employee_user_id: uuid.UUID,
        amount: Decimal,
        paid_at: date,
        note: str | None,
        counterparty_id: uuid.UUID | None,
        ip: str | None,
    ) -> dict:
        _require_super_admin(actor)
        if amount <= Decimal("0"):
            raise HTTPException(status_code=400, detail="Amount must be positive")
        cat = self._repo.get_category_by_code(db, self.ALLOWANCE_CATEGORY_CODE)
        if cat is None:
            raise HTTPException(status_code=500, detail="Allowance category missing")
        money = self._money_from_input(db, "usd", amount, None)
        tx = FinanceTransaction(
            transaction_date=paid_at,
            direction=FinanceDirection.OUT,
            category_id=cat.id,
            counterparty_id=counterparty_id,
            total_amount=money["total_amount"],
            input_currency=money["input_currency"],
            input_amount=money["input_amount"],
            fx_rub_per_usd=money["fx_rub_per_usd"],
            amount_usd=money["amount_usd"],
            amount_rub=money["amount_rub"],
            description="직원 수당 지급",
            notes=note,
            status=FinanceTransactionStatus.CONFIRMED,
            created_by_user_id=actor.id,
        )
        self._repo.add_transaction(db, tx)
        allowance = AllowancePayment(
            employee_user_id=employee_user_id,
            amount=amount,
            paid_at=paid_at,
            note=note,
            finance_transaction_id=tx.id,
        )
        self._repo.add_allowance(db, allowance)
        self._audit(db, actor, "allowance_created", str(employee_user_id), ip, tx.id)
        db.commit()
        db.refresh(allowance)
        return {
            "id": str(allowance.id),
            "employee_user_id": str(employee_user_id),
            "amount": str(amount),
            "paid_at": paid_at.isoformat(),
            "finance_transaction_id": str(tx.id),
        }

    def create_asset_purchase(
        self,
        db: Session,
        actor: User,
        name: str,
        asset_type: CompanyAssetType,
        purchase_amount: Decimal,
        purchased_at: date,
        counterparty_id: uuid.UUID | None,
        notes: str | None,
        ip: str | None,
    ) -> dict:
        _require_super_admin(actor)
        if purchase_amount <= Decimal("0"):
            raise HTTPException(status_code=400, detail="Amount must be positive")
        cat = self._repo.get_category_by_code(db, self.ASSET_CATEGORY_CODE)
        if cat is None:
            raise HTTPException(status_code=500, detail="Asset category missing")
        money = self._money_from_input(db, "usd", purchase_amount, None)
        tx = FinanceTransaction(
            transaction_date=purchased_at,
            direction=FinanceDirection.OUT,
            category_id=cat.id,
            counterparty_id=counterparty_id,
            total_amount=money["total_amount"],
            input_currency=money["input_currency"],
            input_amount=money["input_amount"],
            fx_rub_per_usd=money["fx_rub_per_usd"],
            amount_usd=money["amount_usd"],
            amount_rub=money["amount_rub"],
            description=f"자산 구매: {name}",
            notes=notes,
            status=FinanceTransactionStatus.CONFIRMED,
            created_by_user_id=actor.id,
        )
        self._repo.add_transaction(db, tx)
        asset = CompanyAsset(
            name=name,
            asset_type=asset_type,
            purchase_amount=purchase_amount,
            purchased_at=purchased_at,
            status=CompanyAssetStatus.IN_USE,
            finance_transaction_id=tx.id,
            notes=notes,
        )
        self._repo.add_asset(db, asset)
        tx.asset_id = asset.id
        self._audit(db, actor, "asset_purchase_created", name, ip, tx.id)
        db.commit()
        db.refresh(asset)
        return {
            "id": str(asset.id),
            "name": asset.name,
            "asset_type": asset.asset_type.value,
            "purchase_amount": str(asset.purchase_amount),
            "finance_transaction_id": str(tx.id),
        }

    def category_breakdown(
        self, db: Session, actor: User, date_from: date | None, date_to: date | None
    ) -> list[dict]:
        _require_super_admin(actor)
        rows = self._repo.aggregate_by_category(db, date_from, date_to)
        return [
            {
                "category_id": str(r[0]),
                "category_name": r[1],
                "direction": r[2].value,
                "total": str(r[3]),
            }
            for r in rows
        ]

    def counterparty_breakdown(
        self, db: Session, actor: User, date_from: date | None, date_to: date | None
    ) -> list[dict]:
        _require_super_admin(actor)
        rows = self._repo.aggregate_by_counterparty(db, date_from, date_to)
        return [
            {"counterparty_id": str(r[0]), "name": r[1], "total": str(r[2])}
            for r in rows
        ]

    def export_excel(
        self,
        db: Session,
        actor: User,
        date_from: date | None,
        date_to: date | None,
        ip: str | None,
    ) -> bytes:
        _require_super_admin(actor)
        rows = self._repo.list_transactions(
            db,
            date_from=date_from,
            date_to=date_to,
            direction=None,
            category_id=None,
            counterparty_id=None,
            q=None,
            sort="transaction_date",
            order="asc",
            include_voided=False,
        )
        wb = Workbook()
        ws = wb.active
        ws.title = "finance"
        ws.append(
            [
                "date",
                "direction",
                "amount",
                "category_id",
                "counterparty_id",
                "description",
                "claim_id",
            ]
        )
        for tx in rows:
            ws.append(
                [
                    tx.transaction_date.isoformat(),
                    tx.direction.value,
                    str(tx.total_amount),
                    str(tx.category_id),
                    str(tx.counterparty_id) if tx.counterparty_id else "",
                    tx.description or "",
                    str(tx.assignment_receipt_claim_id)
                    if tx.assignment_receipt_claim_id
                    else "",
                ]
            )
        buf = io.BytesIO()
        wb.save(buf)
        self._audit(db, actor, "finance_export", None, ip)
        db.commit()
        return buf.getvalue()
