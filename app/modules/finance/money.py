"""USD/RUB amounts: 1 USD = X RUB. Display/storage uses ceiling rules."""

from decimal import Decimal, ROUND_CEILING

from fastapi import HTTPException

USD_QUANT = Decimal("0.01")


def ceil_usd(value: Decimal) -> Decimal:
    if value <= 0:
        raise HTTPException(status_code=400, detail="Amount must be positive")
    steps = (value / USD_QUANT).to_integral_value(rounding=ROUND_CEILING)
    return steps * USD_QUANT


def ceil_rub(value: Decimal) -> Decimal:
    if value <= 0:
        raise HTTPException(status_code=400, detail="Amount must be positive")
    return value.to_integral_value(rounding=ROUND_CEILING)


def amounts_from_input(
    input_currency: str,
    input_amount: Decimal,
    fx_rub_per_usd: Decimal,
) -> tuple[Decimal, Decimal, Decimal]:
    """Returns (input_amount normalized, amount_usd, amount_rub)."""
    if fx_rub_per_usd <= Decimal("0"):
        raise HTTPException(status_code=400, detail="Exchange rate must be positive")
    cur = input_currency.lower()
    if cur not in ("usd", "rub"):
        raise HTTPException(status_code=400, detail="input_currency must be usd or rub")
    if input_amount <= Decimal("0"):
        raise HTTPException(status_code=400, detail="Amount must be positive")

    if cur == "usd":
        amount_usd = ceil_usd(input_amount)
        amount_rub = ceil_rub(amount_usd * fx_rub_per_usd)
    else:
        amount_rub = ceil_rub(input_amount)
        amount_usd = ceil_usd(input_amount / fx_rub_per_usd)
    return input_amount, amount_usd, amount_rub
