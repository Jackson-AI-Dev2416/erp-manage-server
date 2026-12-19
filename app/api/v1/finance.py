import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import SuperAdminUser, get_client_ip_dep, verify_csrf
from app.core.database import get_db
from app.models.finance import CompanyAssetType, FinanceDirection
from app.modules.finance.service import FinanceService
from app.schemas.finance import (
    AllowanceCreate,
    AssetPurchaseCreate,
    BackfillReceiptClaimsResponse,
    FinanceCategoryCreate,
    FinanceCategoryResponse,
    FinanceCategoryUpdate,
    FinanceBulkDeactivate,
    FinanceCounterpartyCreate,
    FinanceCounterpartyReorder,
    FinanceCounterpartyResponse,
    FinanceCounterpartyUpdate,
    DefaultExchangeRateResponse,
    DefaultExchangeRateUpdate,
    FinanceSummaryResponse,
    FinanceTransactionCreate,
    FinanceTransactionDetailResponse,
    FinanceTransactionResponse,
    FinanceTransactionRevise,
    FinanceTransactionVoid,
    ReceiptIntegrityReport,
    MonthlyLedgerItem,
)

router = APIRouter(prefix="/finance", tags=["finance"])


def get_finance_service() -> FinanceService:
    return FinanceService()


@router.get("/exchange-rate-default", response_model=DefaultExchangeRateResponse)
def get_default_exchange_rate(
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
) -> DefaultExchangeRateResponse:
    return svc.get_default_exchange_rate(db, actor)


@router.patch(
    "/exchange-rate-default",
    response_model=DefaultExchangeRateResponse,
    dependencies=[Depends(verify_csrf)],
)
def set_default_exchange_rate(
    body: DefaultExchangeRateUpdate,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    ip: str = Depends(get_client_ip_dep),
) -> DefaultExchangeRateResponse:
    return svc.set_default_exchange_rate(db, actor, Decimal(str(body.fx_rub_per_usd)), ip)


@router.get("/summary", response_model=FinanceSummaryResponse)
def finance_summary(
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    year: int | None = Query(default=None),
    month: int | None = Query(default=None, ge=1, le=12),
) -> FinanceSummaryResponse:
    return svc.summary(db, actor, year, month)


@router.get("/monthly-ledger", response_model=list[MonthlyLedgerItem])
def monthly_ledger(
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    year: int = Query(...),
) -> list[MonthlyLedgerItem]:
    return svc.monthly_ledger(db, actor, year)


@router.get("/categories", response_model=list[FinanceCategoryResponse])
def list_categories(
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    direction: str | None = Query(default=None),
) -> list[FinanceCategoryResponse]:
    return svc.list_categories(db, actor, direction)


@router.post(
    "/categories",
    response_model=FinanceCategoryResponse,
    dependencies=[Depends(verify_csrf)],
)
def create_category(
    body: FinanceCategoryCreate,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    ip: str = Depends(get_client_ip_dep),
) -> FinanceCategoryResponse:
    return svc.upsert_category(db, actor, None, body.model_dump(), ip)


@router.patch(
    "/categories/{category_id}",
    response_model=FinanceCategoryResponse,
    dependencies=[Depends(verify_csrf)],
)
def update_category(
    category_id: uuid.UUID,
    body: FinanceCategoryUpdate,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    ip: str = Depends(get_client_ip_dep),
) -> FinanceCategoryResponse:
    data = body.model_dump(exclude_unset=True)
    return svc.upsert_category(db, actor, category_id, data, ip)


@router.get("/counterparties", response_model=list[FinanceCounterpartyResponse])
def list_counterparties(
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    general_only: bool = Query(default=False),
) -> list[FinanceCounterpartyResponse]:
    return svc.list_counterparties(db, actor, general_only=general_only)


@router.post(
    "/counterparties",
    response_model=FinanceCounterpartyResponse,
    dependencies=[Depends(verify_csrf)],
)
def create_counterparty(
    body: FinanceCounterpartyCreate,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    ip: str = Depends(get_client_ip_dep),
) -> FinanceCounterpartyResponse:
    return svc.create_counterparty(db, actor, body.model_dump(), ip)


@router.patch(
    "/counterparties/{counterparty_id}",
    response_model=FinanceCounterpartyResponse,
    dependencies=[Depends(verify_csrf)],
)
def update_counterparty(
    counterparty_id: uuid.UUID,
    body: FinanceCounterpartyUpdate,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    ip: str = Depends(get_client_ip_dep),
) -> FinanceCounterpartyResponse:
    return svc.update_counterparty(
        db, actor, counterparty_id, body.model_dump(exclude_unset=True), ip
    )


@router.post(
    "/counterparties/reorder",
    response_model=list[FinanceCounterpartyResponse],
    dependencies=[Depends(verify_csrf)],
)
def reorder_counterparties(
    body: FinanceCounterpartyReorder,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    ip: str = Depends(get_client_ip_dep),
) -> list[FinanceCounterpartyResponse]:
    ids = [uuid.UUID(s) for s in body.ordered_ids]
    return svc.reorder_counterparties(db, actor, ids, ip)


@router.post(
    "/counterparties/bulk-deactivate",
    dependencies=[Depends(verify_csrf)],
)
def bulk_deactivate_counterparties(
    body: FinanceBulkDeactivate,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    ids = [uuid.UUID(i) for i in body.ids]
    return svc.bulk_deactivate_counterparties(db, actor, ids, ip)


@router.post(
    "/categories/bulk-deactivate",
    dependencies=[Depends(verify_csrf)],
)
def bulk_deactivate_categories(
    body: FinanceBulkDeactivate,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    ids = [uuid.UUID(i) for i in body.ids]
    return svc.bulk_deactivate_categories(db, actor, ids, ip)


@router.delete(
    "/categories/{category_id}",
    dependencies=[Depends(verify_csrf)],
)
def delete_category(
    category_id: uuid.UUID,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    return svc.delete_category(db, actor, category_id, ip)


@router.get("/transactions", response_model=list[FinanceTransactionResponse])
def list_transactions(
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    direction: str | None = Query(default=None),
    category_id: uuid.UUID | None = Query(default=None),
    counterparty_id: uuid.UUID | None = Query(default=None),
    q: str | None = Query(default=None, max_length=128),
    sort: str = Query(default="transaction_date", pattern="^(transaction_date|total_amount|created_at)$"),
    order: str = Query(default="desc", pattern="^(asc|desc)$"),
    include_voided: bool = Query(default=False),
) -> list[FinanceTransactionResponse]:
    d = FinanceDirection(direction) if direction else None
    return svc.list_transactions(
        db,
        actor,
        date_from=date_from,
        date_to=date_to,
        direction=d,
        category_id=category_id,
        counterparty_id=counterparty_id,
        q=q,
        sort=sort,
        order=order,
        include_voided=include_voided,
    )


@router.get("/transactions/{tx_id}", response_model=FinanceTransactionDetailResponse)
def get_transaction(
    tx_id: uuid.UUID,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
) -> FinanceTransactionDetailResponse:
    return svc.get_transaction_detail(db, actor, tx_id)


@router.get("/integrity/receipt-claims", response_model=ReceiptIntegrityReport)
def receipt_integrity(
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
) -> ReceiptIntegrityReport:
    return svc.receipt_integrity_report(db, actor)


@router.post(
    "/transactions",
    response_model=FinanceTransactionResponse,
    dependencies=[Depends(verify_csrf)],
)
def create_transaction(
    body: FinanceTransactionCreate,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    ip: str = Depends(get_client_ip_dep),
) -> FinanceTransactionResponse:
    return svc.create_manual_transaction(
        db,
        actor,
        direction=FinanceDirection(body.direction),
        category_id=uuid.UUID(body.category_id),
        counterparty_id=uuid.UUID(body.counterparty_id) if body.counterparty_id else None,
        transaction_date=body.transaction_date,
        total_amount=Decimal(str(body.total_amount)) if body.total_amount is not None else None,
        unit_price=Decimal(str(body.unit_price)) if body.unit_price is not None else None,
        quantity=Decimal(str(body.quantity)) if body.quantity is not None else None,
        input_currency=body.input_currency,
        input_amount=Decimal(str(body.input_amount)) if body.input_amount is not None else None,
        fx_rub_per_usd=(
            Decimal(str(body.fx_rub_per_usd)) if body.fx_rub_per_usd is not None else None
        ),
        indicator=body.indicator,
        description=body.description,
        notes=body.notes,
        purchase_place=body.purchase_place,
        confirm_immediately=body.confirm_immediately,
        ip=ip,
    )


@router.post(
    "/transactions/{tx_id}/confirm",
    response_model=FinanceTransactionResponse,
    dependencies=[Depends(verify_csrf)],
)
def confirm_transaction(
    tx_id: uuid.UUID,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    ip: str = Depends(get_client_ip_dep),
) -> FinanceTransactionResponse:
    return svc.confirm_transaction(db, actor, tx_id, ip)


@router.patch(
    "/transactions/{tx_id}",
    response_model=FinanceTransactionResponse,
    dependencies=[Depends(verify_csrf)],
)
def revise_transaction(
    tx_id: uuid.UUID,
    body: FinanceTransactionRevise,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    ip: str = Depends(get_client_ip_dep),
) -> FinanceTransactionResponse:
    fields = set(body.model_fields_set)
    payload = body.model_dump(mode="json")
    return svc.revise_transaction(db, actor, tx_id, payload, fields, body.reason, ip)


@router.post(
    "/transactions/{tx_id}/void",
    response_model=FinanceTransactionResponse,
    dependencies=[Depends(verify_csrf)],
)
def void_transaction(
    tx_id: uuid.UUID,
    body: FinanceTransactionVoid,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    ip: str = Depends(get_client_ip_dep),
) -> FinanceTransactionResponse:
    return svc.void_transaction(
        db, actor, tx_id, body.void_reason, body.sync_receipt_claim, ip
    )


@router.post(
    "/allowances",
    dependencies=[Depends(verify_csrf)],
)
def create_allowance(
    body: AllowanceCreate,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    return svc.create_allowance_payment(
        db,
        actor,
        uuid.UUID(body.employee_user_id),
        Decimal(str(body.amount)),
        body.paid_at,
        body.note,
        uuid.UUID(body.counterparty_id) if body.counterparty_id else None,
        ip,
    )


@router.post(
    "/assets",
    dependencies=[Depends(verify_csrf)],
)
def create_asset(
    body: AssetPurchaseCreate,
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    ip: str = Depends(get_client_ip_dep),
) -> dict:
    return svc.create_asset_purchase(
        db,
        actor,
        body.name,
        CompanyAssetType(body.asset_type),
        Decimal(str(body.purchase_amount)),
        body.purchased_at,
        uuid.UUID(body.counterparty_id) if body.counterparty_id else None,
        body.notes,
        ip,
    )


@router.get("/reports/by-category")
def report_by_category(
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
) -> list[dict]:
    return svc.category_breakdown(db, actor, date_from, date_to)


@router.get("/reports/by-counterparty")
def report_by_counterparty(
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
) -> list[dict]:
    return svc.counterparty_breakdown(db, actor, date_from, date_to)


@router.get("/export")
def export_finance(
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    ip: str = Depends(get_client_ip_dep),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
) -> Response:
    data = svc.export_excel(db, actor, date_from, date_to, ip)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="ts3-finance.xlsx"',
            "Cache-Control": "no-store",
        },
    )


@router.post(
    "/backfill/receipt-claims",
    response_model=BackfillReceiptClaimsResponse,
    dependencies=[Depends(verify_csrf)],
)
def backfill_receipt_claims(
    actor: SuperAdminUser,
    db: Session = Depends(get_db),
    svc: FinanceService = Depends(get_finance_service),
    ip: str = Depends(get_client_ip_dep),
) -> BackfillReceiptClaimsResponse:
    return svc.backfill_confirmed_receipt_claims(db, actor, ip)
