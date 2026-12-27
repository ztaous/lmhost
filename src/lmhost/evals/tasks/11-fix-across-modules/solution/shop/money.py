"""Amounts of money as whole cents."""

from decimal import ROUND_HALF_UP, Decimal


def to_cents(amount):
    """Parse an amount such as "12.5" or "3" into cents."""
    return int((Decimal(amount) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def format_cents(cents):
    """Format cents as "12.50"; negative amounts get a leading minus sign."""
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100}.{cents % 100:02d}"
