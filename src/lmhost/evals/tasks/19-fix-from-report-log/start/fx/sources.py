"""Daily rate files: data/rates-YYYY-MM-DD.csv with the columns base,quote,rate."""

import csv
from decimal import Decimal
from pathlib import Path

DATA = Path("data")


def read_rates(day):
    with open(DATA / f"rates-{day}.csv", newline="") as f:
        return {(r["base"], r["quote"]): Decimal(r["rate"]) for r in csv.DictReader(f)}
