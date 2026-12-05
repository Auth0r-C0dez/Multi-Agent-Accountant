from decimal import Decimal, ROUND_HALF_EVEN

CENT = Decimal("0.01")

def money(value: Decimal | str | int) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_EVEN)
