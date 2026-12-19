from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.app_setting import DEFAULT_FX_KEY, AppSetting

DEFAULT_FX_FALLBACK = Decimal("100")


def get_default_fx_rub_per_usd(db: Session) -> Decimal:
    row = db.get(AppSetting, DEFAULT_FX_KEY)
    if row is None:
        return DEFAULT_FX_FALLBACK
    try:
        v = Decimal(row.value)
    except Exception:
        return DEFAULT_FX_FALLBACK
    return v if v > 0 else DEFAULT_FX_FALLBACK


def set_default_fx_rub_per_usd(db: Session, fx: Decimal) -> Decimal:
    if fx <= 0:
        raise ValueError("fx must be positive")
    row = db.get(AppSetting, DEFAULT_FX_KEY)
    if row is None:
        row = AppSetting(key=DEFAULT_FX_KEY, value=str(fx))
        db.add(row)
    else:
        row.value = str(fx)
    db.flush()
    return fx
