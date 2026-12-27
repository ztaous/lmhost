"""Plain-text receipts."""

from .money import format_cents


def receipt(cart, percent=0):
    lines = [f"{item:<20}{quantity:>3} x {format_cents(cents):>8}" for item, cents, quantity in cart.lines]
    lines.append(f"{'subtotal':<26}{format_cents(cart.subtotal()):>8}")
    if percent:
        lines.append(f"{f'discount {percent}%':<26}{format_cents(-cart.discount(percent)):>8}")
    lines.append(f"{'total':<26}{format_cents(cart.total(percent)):>8}")
    return "\n".join(lines)
