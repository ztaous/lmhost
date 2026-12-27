"""Currency conversion of whole cents."""

from decimal import ROUND_HALF_EVEN, Decimal

from .rates import rate


def convert(cents, base, quote, day):
    return int((Decimal(cents) * Decimal(rate(day, base, quote))).quantize(Decimal(1), ROUND_HALF_EVEN))
