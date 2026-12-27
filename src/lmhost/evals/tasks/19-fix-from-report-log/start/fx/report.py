"""Invoice totals in US dollars: python3 -m fx invoices.csv"""

import csv
import sys

from .convert import convert


def totals(path):
    """Per currency: the invoiced cents and their value in US cents on each invoice's day."""
    found = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            cents = int(row["cents"])
            usd = convert(cents, row["currency"], "USD", row["day"])
            own, total = found.get(row["currency"], (0, 0))
            found[row["currency"]] = (own + cents, total + usd)
    return found


def main(path):
    for currency, (own, usd) in sorted(totals(path).items()):
        print(f"{currency} {own / 100:>12,.2f} = USD {usd / 100:>12,.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
