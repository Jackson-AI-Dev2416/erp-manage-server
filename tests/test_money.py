from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.modules.finance.money import amounts_from_input, ceil_rub, ceil_usd


def test_ceil_usd_two_decimals_up() -> None:
    assert ceil_usd(Decimal("10")) == Decimal("10.00")
    assert ceil_usd(Decimal("10.001")) == Decimal("10.01")
    assert ceil_usd(Decimal("10.0001")) == Decimal("10.01")


def test_ceil_rub_integer_up() -> None:
    assert ceil_rub(Decimal("3000")) == Decimal("3000")
    assert ceil_rub(Decimal("3000.1")) == Decimal("3001")


def test_rub_input() -> None:
    _, usd, rub = amounts_from_input("rub", Decimal("3000"), Decimal("100"))
    assert rub == Decimal("3000")
    assert usd == Decimal("30.00")


def test_usd_input() -> None:
    _, usd, rub = amounts_from_input("usd", Decimal("10"), Decimal("95.5"))
    assert usd == Decimal("10.00")
    assert rub == Decimal("956")


def test_invalid_currency() -> None:
    with pytest.raises(HTTPException):
        amounts_from_input("eur", Decimal("1"), Decimal("100"))
