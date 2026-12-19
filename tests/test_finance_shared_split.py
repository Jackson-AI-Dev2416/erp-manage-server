from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.modules.finance.service import FinanceService


def test_split_amount_puts_remainder_on_last() -> None:
    parts = FinanceService._split_amount(Decimal("100.00"), 3, Decimal("0.01"))
    assert parts == [Decimal("33.33"), Decimal("33.33"), Decimal("33.34")]
    assert sum(parts) == Decimal("100.00")


def test_split_amount_rub_integer() -> None:
    parts = FinanceService._split_amount(Decimal("100"), 3, Decimal("1"))
    assert parts == [Decimal("33"), Decimal("33"), Decimal("34")]
    assert sum(parts) == Decimal("100")


def test_split_amount_single_target() -> None:
    parts = FinanceService._split_amount(Decimal("12.50"), 1, Decimal("0.01"))
    assert parts == [Decimal("12.50")]


def test_split_amount_too_small() -> None:
    with pytest.raises(HTTPException) as exc:
        FinanceService._split_amount(Decimal("0.02"), 3, Decimal("0.01"))
    assert exc.value.status_code == 400
