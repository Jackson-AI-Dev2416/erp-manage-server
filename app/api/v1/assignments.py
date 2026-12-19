import uuid

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from app.api.deps import MfaCompleteUser, get_client_ip_dep, verify_csrf
from app.core.database import get_db
from app.modules.assignments.service import AssignmentService
from app.schemas.assignments import (
    AssignmentClose,
    AssignmentCreate,
    AssignmentDetailResponse,
    AssignmentResponse,
    AssignmentSummary,
    AssignmentUpdate,
    ReceiptClaimCreate,
    ReceiptClaimResponse,
)

router = APIRouter(prefix="/assignments", tags=["assignments"])


def get_assignment_service() -> AssignmentService:
    return AssignmentService()


@router.get("/summary", response_model=AssignmentSummary)
def assignment_summary(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: AssignmentService = Depends(get_assignment_service),
) -> AssignmentSummary:
    return svc.summary(db, actor)


@router.get("", response_model=list[AssignmentResponse])
def list_assignments(
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: AssignmentService = Depends(get_assignment_service),
    ip: str = Depends(get_client_ip_dep),
    owner_user_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=128),
    sort: str = Query(
        default="updated_at",
        pattern="^(title|updated_at|due_date|amount_usd|status)$",
    ),
    order: str = Query(default="desc", pattern="^(asc|desc)$"),
) -> list[AssignmentResponse]:
    return svc.list_assignments(
        db,
        actor,
        owner_user_id=owner_user_id,
        status=status,
        q=q,
        sort=sort,
        order=order,
        ip=ip,
    )


@router.post("", response_model=AssignmentResponse, dependencies=[Depends(verify_csrf)])
def create_assignment(
    body: AssignmentCreate,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: AssignmentService = Depends(get_assignment_service),
    ip: str = Depends(get_client_ip_dep),
) -> AssignmentResponse:
    return svc.create(db, actor, body.model_dump(mode="json"), ip)


@router.get("/{assignment_id}/calendar-events")
def assignment_calendar_events(
    assignment_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
) -> list[dict]:
    from app.modules.calendar.service import CalendarService

    return CalendarService().events_for_assignment(db, actor, assignment_id)


@router.get("/{assignment_id}", response_model=AssignmentDetailResponse)
def get_assignment(
    assignment_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: AssignmentService = Depends(get_assignment_service),
    ip: str = Depends(get_client_ip_dep),
) -> AssignmentDetailResponse:
    return svc.get_detail(db, actor, assignment_id, ip)


@router.patch(
    "/{assignment_id}",
    response_model=AssignmentResponse,
    dependencies=[Depends(verify_csrf)],
)
def update_assignment(
    assignment_id: uuid.UUID,
    body: AssignmentUpdate,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: AssignmentService = Depends(get_assignment_service),
    ip: str = Depends(get_client_ip_dep),
) -> AssignmentResponse:
    fields_set = set(body.model_fields_set)
    return svc.update(
        db,
        actor,
        assignment_id,
        body.model_dump(mode="json"),
        fields_set,
        ip,
    )


@router.post(
    "/{assignment_id}/close",
    response_model=AssignmentResponse,
    dependencies=[Depends(verify_csrf)],
)
def close_assignment(
    assignment_id: uuid.UUID,
    body: AssignmentClose,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: AssignmentService = Depends(get_assignment_service),
    ip: str = Depends(get_client_ip_dep),
) -> AssignmentResponse:
    return svc.close(
        db,
        actor,
        assignment_id,
        body.close_reason,
        body.mark_completed,
        body.actual_end_date,
        ip,
    )


@router.post(
    "/{assignment_id}/receipt-claims",
    response_model=ReceiptClaimResponse,
    dependencies=[Depends(verify_csrf)],
)
def create_receipt_claim(
    assignment_id: uuid.UUID,
    body: ReceiptClaimCreate,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: AssignmentService = Depends(get_assignment_service),
    ip: str = Depends(get_client_ip_dep),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> ReceiptClaimResponse:
    from decimal import Decimal

    fx = Decimal(str(body.fx_rub_per_usd)) if body.fx_rub_per_usd is not None else None
    return svc.create_receipt_claim(
        db,
        actor,
        assignment_id,
        body.input_currency,
        Decimal(str(body.input_amount)),
        fx,
        body.note,
        idempotency_key,
        ip,
    )


@router.post(
    "/{assignment_id}/receipt-claims/{claim_id}/confirm",
    response_model=ReceiptClaimResponse,
    dependencies=[Depends(verify_csrf)],
)
def confirm_receipt_claim(
    assignment_id: uuid.UUID,
    claim_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: AssignmentService = Depends(get_assignment_service),
    ip: str = Depends(get_client_ip_dep),
) -> ReceiptClaimResponse:
    return svc.confirm_claim(db, actor, assignment_id, claim_id, ip)


@router.post(
    "/{assignment_id}/receipt-claims/{claim_id}/reject",
    response_model=ReceiptClaimResponse,
    dependencies=[Depends(verify_csrf)],
)
def reject_receipt_claim(
    assignment_id: uuid.UUID,
    claim_id: uuid.UUID,
    actor: MfaCompleteUser,
    db: Session = Depends(get_db),
    svc: AssignmentService = Depends(get_assignment_service),
    ip: str = Depends(get_client_ip_dep),
) -> ReceiptClaimResponse:
    return svc.reject_claim(db, actor, assignment_id, claim_id, ip)
