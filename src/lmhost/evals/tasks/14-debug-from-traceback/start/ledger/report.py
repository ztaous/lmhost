"""Monthly summaries."""

from collections import defaultdict

from .categories import sort_key
from .money import format_cents


def monthly_summary(entries):
    """Totals per month, currency and category; spending is negative."""
    totals = defaultdict(int)
    for entry in entries:
        totals[(entry.date.strftime("%Y-%m"), entry.currency, entry.category)] += entry.cents
    lines = []
    for month in sorted({key[0] for key in totals}):
        lines.append(month)
        for currency in sorted({key[1] for key in totals if key[0] == month}):
            keys = sorted((k for k in totals if k[:2] == (month, currency)), key=lambda k: sort_key(k[2]))
            for key in keys:
                lines.append(f"  {currency} {key[2]:<10} {format_cents(totals[key]):>12}")
    return "\n".join(lines)
