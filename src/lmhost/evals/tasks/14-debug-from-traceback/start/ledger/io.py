"""Bank export files."""

import csv

from .model import Entry
from .parse import parse_amount, parse_date


def read_entries(path):
    """Entries of a CSV export with the columns date, payee, amount, currency, category."""
    with open(path, newline="") as f:
        return [row_entry(row) for row in csv.DictReader(f)]


def row_entry(row):
    return Entry(
        date=parse_date(row["date"]),
        payee=row["payee"].strip(),
        cents=parse_amount(row["amount"], row["currency"]),
        currency=row["currency"],
        category=row["category"] or "other",
    )
