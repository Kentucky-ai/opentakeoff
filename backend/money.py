"""Decimal arithmetic for ledgers only. Legacy price_model stays float-based."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CENT = Decimal("0.01")
ZERO = Decimal("0")


def decimal(value, *, negative=True):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("Money and quantities must be numbers") from exc
    if not result.is_finite() or abs(result) > Decimal("1e12") or (not negative and result < ZERO):
        raise ValueError("Money and quantities must be finite, within 1e12, and non-negative where required")
    return result


def money(value):
    return decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def text(value):
    return format(money(value), ".2f")


def extension(qty, unit_cost):
    return money(decimal(qty) * decimal(unit_cost, negative=False))
