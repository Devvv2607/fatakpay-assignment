from decimal import ROUND_HALF_EVEN, Decimal

PAISA = Decimal("0.01")


def to_money(value: Decimal | int | str) -> Decimal:
    """Convert to a Decimal rounded to paise. Floats are rejected on purpose."""
    if isinstance(value, (bool, float)):
        raise TypeError("money must be Decimal, int or str, never float")
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    return value.quantize(PAISA, rounding=ROUND_HALF_EVEN)
