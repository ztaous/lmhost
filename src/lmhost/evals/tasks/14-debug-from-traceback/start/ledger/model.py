"""Ledger entries."""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Entry:
    date: date
    payee: str
    cents: int
    currency: str
    category: str
