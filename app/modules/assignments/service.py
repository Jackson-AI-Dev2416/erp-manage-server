import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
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
from app.models.user import User, UserRole
from app.modules.assignments.repository import AssignmentRepository
from app.modules.auth.repository import AuthRepository
from app.modules.calendar.service import CalendarService
from app.modules.finance.dates import company_today
from app.modules.finance.money import amounts_from_input, ceil_usd
from app.modules.finance.service import FinanceService
from app.core.config import get_settings
from app.modules.system.company_timezone import get_company_timezone
from app.modules.system.settings import get_default_fx_rub_per_usd
from app.models.finance import FinanceInputCurrency
from app.modules.notifications.service import NotificationService

_ALLOWED_TRANSITIONS: dict[AssignmentStatus, set[AssignmentStatus]] = {
    AssignmentStatus.DRAFT: {AssignmentStatus.IN_PROGRESS},
    AssignmentStatus.IN_PROGRESS: {AssignmentStatus.CLOSED},
    AssignmentStatus.CLOSED: set(),
}


class AssignmentService:
    def __init__(
        self,
        repository: AssignmentRepository | None = None,
        user_repo: AuthRepository | None = None,
        finance: FinanceService | None = None,
    ) -> None:
        self._repo = repository or AssignmentRepository()
        self._users = user_repo or AuthRepository()
        self._finance = finance or FinanceService()
        self._notify = NotificationService()
        self._calendar = CalendarService()

    def _is_admin(self, actor: User) -> bool:
        return actor.role in (UserRole.SUPER_ADMIN, UserRole.EMPLOYEE_ADMIN)

    def _can_manage_assignment(self, actor: User, assignment: Assignment) -> bool:
        if self._is_admin(actor):
            return True
        return assignment.owner_user_id == actor.id

    def _require_access(self, actor: User, assignment: Assignment) -> None:
        if not self._can_manage_assignment(actor, assignment):
            raise HTTPException(status_code=403, detail="Forbidden")

    def _require_admin(self, actor: User) -> None:
        if not self._is_admin(actor):
            raise HTTPException(status_code=403, detail="Forbidden")

    def _audit(
        self,
        db: Session,
        assignment_id: uuid.UUID,
        actor: User | None,
        event_type: str,
        detail: str | None,
        ip: str | None,
    ) -> None:
        self._repo.add_audit(
            db,
            AssignmentAuditEvent(
                assignment_id=assignment_id,
                actor_user_id=actor.id if actor else None,
                event_type=event_type,
                detail=detail,
                ip_address=ip,
            ),
        )

    def _money_totals(self, db: Session, assignment: Assignment) -> tuple[Decimal, Decimal]:
        confirmed = self._repo.sum_claims(
            db, assignment.id, [ReceiptClaimStatus.CONFIRMED]
        )
        pending = self._repo.sum_claims(
            db, assignment.id, [ReceiptClaimStatus.PENDING]
        )
        return confirmed, pending

    def _to_response(
        self, db: Session, assignment: Assignment, owner_name: str | None = None
    ) -> dict:
        confirmed, pending = self._money_totals(db, assignment)
        remaining = assignment.amount_usd - confirmed
        return {
            "id": str(assignment.id),
            "title": assignment.title,
            "description": assignment.description,
            "notes": assignment.notes,
            "owner_user_id": str(assignment.owner_user_id),
            "owner_display_name": owner_name,
            "amount_usd": str(assignment.amount_usd),
            "status": assignment.status.value,
            "progress_percent": assignment.progress_percent,
            "start_date": assignment.start_date,
            "due_date": assignment.due_date,
            "actual_end_date": assignment.actual_end_date,
            "completed_at": assignment.completed_at,
            "closed_at": assignment.closed_at,
            "close_reason": assignment.close_reason,
            "created_at": assignment.created_at,
            "updated_at": assignment.updated_at,
            "confirmed_received_usd": str(confirmed),
            "pending_received_usd": str(pending),
            "remaining_usd": str(remaining),
            "payment_complete": remaining <= Decimal("0"),
        }

    def _claim_to_dict(self, claim: AssignmentReceiptClaim) -> dict:
        return {
            "id": str(claim.id),
            "assignment_id": str(claim.assignment_id),
            "amount_usd": str(claim.amount_usd),
            "amount_rub": str(claim.amount_rub),
            "input_currency": claim.input_currency.value,
            "input_amount": str(claim.input_amount),
            "fx_rub_per_usd": str(claim.fx_rub_per_usd),
            "status": claim.status.value,
            "claimed_by_user_id": str(claim.claimed_by_user_id),
            "claimed_at": claim.claimed_at,
            "note": claim.note,
            "confirmed_at": claim.confirmed_at,
            "idempotency_key": claim.idempotency_key,
        }

    def _validate_status_transition(
        self, current: AssignmentStatus, new: AssignmentStatus
    ) -> None:
        if current == new:
            return
        allowed = _ALLOWED_TRANSITIONS.get(current, set())
        if new not in allowed:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid status transition from {current.value} to {new.value}",
            )

    def _validate_amount_floor(
        self, db: Session, assignment: Assignment, new_amount: Decimal
    ) -> None:
        confirmed, _ = self._money_totals(db, assignment)
        if new_amount < confirmed:
            raise HTTPException(
                status_code=400,
                detail="Assignment amount cannot be less than confirmed receipts",
            )

    def summary(self, db: Session, actor: User) -> dict:
        if self._is_admin(actor):
            counts = self._repo.count_by_status(db)
            return {
                "total": counts["total"],
                "draft": counts["draft"],
                "in_progress": counts["in_progress"],
                "closed": counts["closed"],
                "my_in_progress": None,
            }
        counts = self._repo.count_by_status(db, owner_user_id=actor.id)
        return {
            "total": counts["total"],
            "draft": counts["draft"],
            "in_progress": counts["in_progress"],
            "closed": counts["closed"],
            "my_in_progress": counts["in_progress"],
        }

    def list_assignments(
        self,
        db: Session,
        actor: User,
        *,
        owner_user_id: uuid.UUID | None,
        status: str | None,
        q: str | None,
        sort: str,
        order: str,
        ip: str | None,
    ) -> list[dict]:
        owner_filter: uuid.UUID | None = None
        if self._is_admin(actor):
            owner_filter = owner_user_id
        else:
            owner_filter = actor.id
            if owner_user_id and owner_user_id != actor.id:
                raise HTTPException(status_code=403, detail="Forbidden")

        st: AssignmentStatus | None = None
        if status:
            try:
                st = AssignmentStatus(status)
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid status")

        rows = self._repo.list_assignments(
            db,
            owner_user_id=owner_filter,
            status=st,
            q=q,
            sort=sort,
            order=order,
        )
        out: list[dict] = []
        for a in rows:
            owner = self._users.get_user_by_id(db, a.owner_user_id)
            out.append(
                self._to_response(db, a, owner.display_name if owner else None)
            )
        return out

    def create(
        self,
        db: Session,
        actor: User,
        data: dict,
        ip: str | None,
    ) -> dict:
        if self._is_admin(actor):
            raw_owner = data.get("owner_user_id")
            if not raw_owner:
                raise HTTPException(status_code=400, detail="owner_user_id is required")
            owner_id = uuid.UUID(raw_owner)
        elif actor.role == UserRole.EMPLOYEE:
            owner_id = actor.id
            raw_owner = data.get("owner_user_id")
            if raw_owner and uuid.UUID(raw_owner) != actor.id:
                raise HTTPException(status_code=403, detail="Forbidden")
        else:
            raise HTTPException(status_code=403, detail="Forbidden")

        owner = self._users.get_user_by_id(db, owner_id)
        if owner is None or owner.role != UserRole.EMPLOYEE:
            raise HTTPException(status_code=400, detail="Owner must be an active employee user")
        if owner_id != actor.id and not owner.is_active:
            raise HTTPException(status_code=400, detail="Owner must be active")

        try:
            st = AssignmentStatus(data.get("status", "draft"))
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid status")

        assignment = Assignment(
            title=data["title"],
            description=data.get("description"),
            notes=data.get("notes"),
            owner_user_id=owner_id,
            amount_usd=ceil_usd(Decimal(str(data["amount_usd"]))),
            status=st,
            start_date=data.get("start_date"),
            due_date=data.get("due_date"),
            created_by_user_id=actor.id,
        )
        self._repo.create(db, assignment)
        self._repo.add_owner_history(
            db,
            AssignmentOwnerHistory(
                assignment_id=assignment.id,
                previous_owner_user_id=None,
                new_owner_user_id=owner_id,
                changed_by_user_id=actor.id,
            ),
        )
        if st != AssignmentStatus.DRAFT:
            self._repo.add_status_history(
                db,
                AssignmentStatusHistory(
                    assignment_id=assignment.id,
                    from_status=None,
                    to_status=st.value,
                    note="created",
                    recorded_by_user_id=actor.id,
                ),
            )
        self._audit(db, assignment.id, actor, "assignment_created", assignment.title, ip)
        if owner_id != actor.id:
            self._notify.emit(
                db,
                user_id=owner_id,
                notification_type="assignment_assigned",
                title="새 과제가 배정되었습니다",
                body=assignment.title[:500],
                link_path=f"/assignments/{assignment.id}",
                dedupe_key=f"assignment_assigned:{assignment.id}:{owner_id}",
            )
        self._calendar.sync_assignment_due(
            db, actor, assignment.id, assignment.title, assignment.due_date
        )
        db.commit()
        db.refresh(assignment)
        return self._to_response(db, assignment, owner.display_name)

    def get_detail(
        self, db: Session, actor: User, assignment_id: uuid.UUID, ip: str | None
    ) -> dict:
        assignment = self._repo.get_by_id(db, assignment_id)
        if assignment is None:
            raise HTTPException(status_code=404, detail="Assignment not found")
        self._require_access(actor, assignment)
        owner = self._users.get_user_by_id(db, assignment.owner_user_id)
        base = self._to_response(
            db, assignment, owner.display_name if owner else None
        )
        claims = [self._claim_to_dict(c) for c in self._repo.list_claims(db, assignment_id)]
        audit = [
            {
                "id": str(e.id),
                "event_type": e.event_type,
                "detail": e.detail,
                "actor_user_id": str(e.actor_user_id) if e.actor_user_id else None,
                "created_at": e.created_at,
            }
            for e in self._repo.list_audit(db, assignment_id)
        ]
        status_hist = [
            {
                "id": str(h.id),
                "from_status": h.from_status,
                "to_status": h.to_status,
                "note": h.note,
                "recorded_by_user_id": (
                    str(h.recorded_by_user_id) if h.recorded_by_user_id else None
                ),
                "created_at": h.created_at,
            }
            for h in self._repo.list_status_history(db, assignment_id)
        ]
        owner_hist = [
            {
                "id": str(h.id),
                "previous_owner_user_id": (
                    str(h.previous_owner_user_id) if h.previous_owner_user_id else None
                ),
                "new_owner_user_id": str(h.new_owner_user_id),
                "changed_by_user_id": (
                    str(h.changed_by_user_id) if h.changed_by_user_id else None
                ),
                "created_at": h.created_at,
            }
            for h in self._repo.list_owner_history(db, assignment_id)
        ]
        return {
            **base,
            "receipt_claims": claims,
            "audit_events": audit,
            "status_history": status_hist,
            "owner_history": owner_hist,
        }

    def update(
        self,
        db: Session,
        actor: User,
        assignment_id: uuid.UUID,
        data: dict,
        fields_set: set[str],
        ip: str | None,
    ) -> dict:
        assignment = self._repo.get_by_id(db, assignment_id)
        if assignment is None:
            raise HTTPException(status_code=404, detail="Assignment not found")
        self._require_access(actor, assignment)

        if assignment.status == AssignmentStatus.CLOSED:
            allowed_when_closed = {"notes", "description"}
            if fields_set - allowed_when_closed:
                raise HTTPException(
                    status_code=400,
                    detail="Closed assignments allow only notes/description updates",
                )

        if "owner_user_id" in fields_set and data.get("owner_user_id"):
            if not self._is_admin(actor):
                raise HTTPException(status_code=403, detail="Only admins can reassign")
            new_owner = uuid.UUID(data["owner_user_id"])
            user = self._users.get_user_by_id(db, new_owner)
            if user is None or user.role != UserRole.EMPLOYEE:
                raise HTTPException(status_code=400, detail="Invalid owner")
            if new_owner != assignment.owner_user_id:
                prev = assignment.owner_user_id
                assignment.owner_user_id = new_owner
                self._repo.add_owner_history(
                    db,
                    AssignmentOwnerHistory(
                        assignment_id=assignment.id,
                        previous_owner_user_id=prev,
                        new_owner_user_id=new_owner,
                        changed_by_user_id=actor.id,
                    ),
                )
                self._audit(db, assignment.id, actor, "owner_changed", str(new_owner), ip)
                self._notify.emit(
                    db,
                    user_id=new_owner,
                    notification_type="assignment_owner_changed",
                    title="과제 담당자로 지정되었습니다",
                    body=assignment.title[:500],
                    link_path=f"/assignments/{assignment.id}",
                    dedupe_key=f"assignment_owner:{assignment.id}:{new_owner}",
                )

        if "title" in fields_set and data.get("title") is not None:
            assignment.title = data["title"]
        if "description" in fields_set:
            assignment.description = data.get("description")
        if "notes" in fields_set:
            assignment.notes = data.get("notes")
        if "start_date" in fields_set:
            assignment.start_date = data.get("start_date")
        if "due_date" in fields_set:
            assignment.due_date = data.get("due_date")
        if "actual_end_date" in fields_set:
            assignment.actual_end_date = data.get("actual_end_date")
            self._calendar.sync_assignment_due(
                db, actor, assignment.id, assignment.title, assignment.due_date
            )
            if assignment.due_date and assignment.owner_user_id:
                self._notify.emit(
                    db,
                    user_id=assignment.owner_user_id,
                    notification_type="assignment_due_soon",
                    title="과제 마감일이 설정되었습니다",
                    body=assignment.title[:500],
                    link_path=f"/assignments/{assignment.id}",
                    dedupe_key=f"assignment_due:{assignment.id}:{assignment.due_date}",
                )
        if "amount_usd" in fields_set and data.get("amount_usd") is not None:
            if not self._is_admin(actor):
                raise HTTPException(status_code=403, detail="Only admins can change amount")
            new_amt = ceil_usd(Decimal(str(data["amount_usd"])))
            self._validate_amount_floor(db, assignment, new_amt)
            assignment.amount_usd = new_amt

        if "progress_percent" in fields_set and data.get("progress_percent") is not None:
            assignment.progress_percent = int(data["progress_percent"])

        if "status" in fields_set and data.get("status") is not None:
            new_st = AssignmentStatus(data["status"])
            if not self._is_admin(actor) and new_st == AssignmentStatus.DRAFT:
                raise HTTPException(status_code=403, detail="Employees cannot set draft")
            self._apply_status_change(
                db, assignment, new_st, data.get("status_note"), actor, ip
            )

        self._audit(db, assignment.id, actor, "assignment_updated", None, ip)
        db.commit()
        db.refresh(assignment)
        owner = self._users.get_user_by_id(db, assignment.owner_user_id)
        return self._to_response(db, assignment, owner.display_name if owner else None)

    def _apply_status_change(
        self,
        db: Session,
        assignment: Assignment,
        new_st: AssignmentStatus,
        note: str | None,
        actor: User,
        ip: str | None,
    ) -> None:
        old = assignment.status
        if old == new_st:
            return
        self._validate_status_transition(old, new_st)
        assignment.status = new_st
        now = datetime.now(timezone.utc)
        if new_st == AssignmentStatus.CLOSED:
            assignment.closed_at = now
            if assignment.completed_at is None:
                assignment.completed_at = now
            if assignment.actual_end_date is None:
                settings = get_settings()
                tz = get_company_timezone(db, settings.company_timezone)
                assignment.actual_end_date = company_today(tz)
        self._repo.add_status_history(
            db,
            AssignmentStatusHistory(
                assignment_id=assignment.id,
                from_status=old.value,
                to_status=new_st.value,
                note=note,
                recorded_by_user_id=actor.id,
            ),
        )
        self._audit(
            db,
            assignment.id,
            actor,
            "status_changed",
            f"{old.value}->{new_st.value}",
            ip,
        )
        self._notify.emit(
            db,
            user_id=assignment.owner_user_id,
            notification_type="assignment_status_changed",
            title="과제 상태가 변경되었습니다",
            body=f"{assignment.title} → {new_st.value}",
            link_path=f"/assignments/{assignment.id}",
            dedupe_key=f"assignment_status:{assignment.id}:{new_st.value}",
        )

    def close(
        self,
        db: Session,
        actor: User,
        assignment_id: uuid.UUID,
        close_reason: str | None,
        mark_completed: bool,
        actual_end_date: date | None,
        ip: str | None,
    ) -> dict:
        assignment = self._repo.get_by_id(db, assignment_id)
        if assignment is None:
            raise HTTPException(status_code=404, detail="Assignment not found")
        self._require_access(actor, assignment)
        if assignment.status == AssignmentStatus.CLOSED:
            raise HTTPException(status_code=400, detail="Already closed")
        self._apply_status_change(
            db,
            assignment,
            AssignmentStatus.CLOSED,
            close_reason,
            actor,
            ip,
        )
        assignment.close_reason = close_reason
        if actual_end_date is not None:
            assignment.actual_end_date = actual_end_date
        if mark_completed:
            assignment.completed_at = datetime.now(timezone.utc)
        self._audit(db, assignment.id, actor, "assignment_closed", close_reason, ip)
        db.commit()
        db.refresh(assignment)
        owner = self._users.get_user_by_id(db, assignment.owner_user_id)
        return self._to_response(db, assignment, owner.display_name if owner else None)

    def create_receipt_claim(
        self,
        db: Session,
        actor: User,
        assignment_id: uuid.UUID,
        input_currency: str,
        input_amount: Decimal,
        fx_rub_per_usd: Decimal | None,
        note: str | None,
        idempotency_key: str | None,
        ip: str | None,
    ) -> dict:
        assignment = self._repo.get_by_id(db, assignment_id)
        if assignment is None:
            raise HTTPException(status_code=404, detail="Assignment not found")
        self._require_access(actor, assignment)
        if assignment.status == AssignmentStatus.CLOSED:
            raise HTTPException(status_code=400, detail="Cannot add claims to closed assignment")

        if idempotency_key:
            existing = self._repo.get_claim_by_idempotency(
                db, assignment_id, idempotency_key
            )
            if existing:
                return self._claim_to_dict(existing)

        fx = fx_rub_per_usd if fx_rub_per_usd is not None else get_default_fx_rub_per_usd(db)
        _, amount_usd, amount_rub = amounts_from_input(input_currency, input_amount, fx)

        confirmed, pending = self._money_totals(db, assignment)
        if confirmed + pending + amount_usd > assignment.amount_usd:
            raise HTTPException(
                status_code=400,
                detail="Receipt total would exceed assignment amount",
            )

        claim = AssignmentReceiptClaim(
            assignment_id=assignment_id,
            amount_usd=amount_usd,
            amount_rub=amount_rub,
            input_currency=FinanceInputCurrency(input_currency.lower()),
            input_amount=input_amount,
            fx_rub_per_usd=fx,
            claimed_by_user_id=actor.id,
            note=note,
            idempotency_key=idempotency_key,
        )
        try:
            self._repo.add_claim(db, claim)
            self._audit(
                db,
                assignment_id,
                actor,
                "receipt_claim_created",
                str(amount_usd),
                ip,
            )
            db.commit()
            db.refresh(claim)
            return self._claim_to_dict(claim)
        except IntegrityError:
            db.rollback()
            if idempotency_key:
                existing = self._repo.get_claim_by_idempotency(
                    db, assignment_id, idempotency_key
                )
                if existing:
                    return self._claim_to_dict(existing)
            raise

    def confirm_claim(
        self,
        db: Session,
        actor: User,
        assignment_id: uuid.UUID,
        claim_id: uuid.UUID,
        ip: str | None,
    ) -> dict:
        if actor.role != UserRole.SUPER_ADMIN:
            raise HTTPException(status_code=403, detail="Only super admin can confirm receipts")
        assignment = self._repo.get_by_id(db, assignment_id)
        if assignment is None:
            raise HTTPException(status_code=404, detail="Assignment not found")
        claim = self._repo.get_claim_for_update(db, claim_id)
        if claim is None or claim.assignment_id != assignment_id:
            raise HTTPException(status_code=404, detail="Claim not found")
        if claim.status == ReceiptClaimStatus.PENDING:
            confirmed = self._repo.sum_claims(
                db, assignment_id, [ReceiptClaimStatus.CONFIRMED]
            )
            if confirmed + claim.amount_usd > assignment.amount_usd:
                raise HTTPException(
                    status_code=400, detail="Would exceed assignment amount"
                )
        try:
            claim, _tx = self._finance.confirm_receipt_claim_with_finance(
                db, actor, claim, assignment, ip
            )
            self._audit(
                db, assignment_id, actor, "receipt_claim_confirmed", str(claim_id), ip
            )
            self._notify.emit(
                db,
                user_id=claim.claimed_by_user_id,
                notification_type="receipt_claim_confirmed",
                title="수금 신고가 확정되었습니다",
                body="담당자 확인이 완료되었습니다.",
                link_path=f"/assignments/{assignment_id}",
                dedupe_key=f"receipt_confirmed:{claim_id}",
            )
            db.commit()
        except HTTPException:
            db.rollback()
            raise
        except Exception:
            db.rollback()
            raise
        db.refresh(claim)
        return self._claim_to_dict(claim)

    def reject_claim(
        self,
        db: Session,
        actor: User,
        assignment_id: uuid.UUID,
        claim_id: uuid.UUID,
        ip: str | None,
    ) -> dict:
        if actor.role != UserRole.SUPER_ADMIN:
            raise HTTPException(status_code=403, detail="Only super admin can reject receipts")
        claim = self._repo.get_claim(db, claim_id)
        if claim is None or claim.assignment_id != assignment_id:
            raise HTTPException(status_code=404, detail="Claim not found")
        if claim.status != ReceiptClaimStatus.PENDING:
            raise HTTPException(status_code=400, detail="Claim is not pending")
        claim.status = ReceiptClaimStatus.REJECTED
        self._audit(db, assignment_id, actor, "receipt_claim_rejected", str(claim_id), ip)
        self._notify.emit(
            db,
            user_id=claim.claimed_by_user_id,
            notification_type="receipt_claim_rejected",
            title="수금 신고가 반려되었습니다",
            body="담당자에게 문의하세요.",
            link_path=f"/assignments/{assignment_id}",
            dedupe_key=f"receipt_rejected:{claim_id}",
        )
        db.commit()
        db.refresh(claim)
        return self._claim_to_dict(claim)
