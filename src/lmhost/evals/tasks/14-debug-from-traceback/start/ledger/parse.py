"""Field parsers for bank exports."""

import re
from datetime import date

AMOUNT = re.compile(r"\d{1,3}(,\d{3})*(\.\d+)?|\d+(\.\d+)?")


def parse_date(text):
    """A date written as 2026-11-03."""
    year, month, day = (int(part) for part in text.strip().split("-"))
    return date(year, month, day)


def parse_amount(text, currency):
    """Cents of an amount. Exports write amounts in the style of their currency's country."""
    text = text.strip().replace(" ", "")
    negative = text.startswith("-")
    text = text.lstrip("-")
    if not AMOUNT.fullmatch(text):
        raise ValueError(f"amount not understood: {text!r}")
    cents = round(float(text.replace(",", "")) * 100)
    return -cents if negative else cents
