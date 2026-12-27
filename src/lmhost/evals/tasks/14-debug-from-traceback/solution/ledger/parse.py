"""Field parsers for bank exports."""

import re
from datetime import date

# Thousands separator and decimal mark of each currency's export style.
STYLES = {"EUR": (".", ",")}
DEFAULT_STYLE = (",", ".")


def parse_date(text):
    """A date written as 2026-11-03."""
    year, month, day = (int(part) for part in text.strip().split("-"))
    return date(year, month, day)


def parse_amount(text, currency):
    """Cents of an amount. Exports write amounts in the style of their currency's country."""
    thousands, mark = STYLES.get(currency, DEFAULT_STYLE)
    text = text.strip().replace(" ", "")
    negative = text.startswith("-")
    plain = text.lstrip("-").replace(thousands, "").replace(mark, ".")
    if not re.fullmatch(r"\d+(\.\d+)?", plain):
        raise ValueError(f"amount not understood: {text!r}")
    cents = round(float(plain) * 100)
    return -cents if negative else cents
