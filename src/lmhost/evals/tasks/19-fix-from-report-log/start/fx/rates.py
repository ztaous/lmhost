"""Exchange rates by day."""

from .cache import memo
from .sources import read_rates


@memo
def day_rates(day):
    return read_rates(day)


@memo
def rate(day, base, quote):
    """Units of quote for one unit of base on day."""
    if base == quote:
        return 1
    table = day_rates(day)
    if (base, quote) in table:
        return table[(base, quote)]
    if (quote, base) in table:
        return 1 / table[(quote, base)]
    raise LookupError(f"no {base}/{quote} rate on {day}")
