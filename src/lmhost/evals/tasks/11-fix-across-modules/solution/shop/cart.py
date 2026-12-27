"""A shopping cart."""

from .money import to_cents


class Cart:
    def __init__(self):
        self.lines = []

    def add(self, item, price, quantity=1):
        """Add `quantity` of `item` at `price`, a string such as "4.99"."""
        if quantity < 1:
            raise ValueError("quantity must be at least 1")
        self.lines.append((item, to_cents(price), quantity))

    def subtotal(self):
        return sum(cents * quantity for _, cents, quantity in self.lines)

    def discount(self, percent):
        """The discount in cents for `percent` off the subtotal, rounded to the nearest cent (halves up)."""
        return (self.subtotal() * percent + 50) // 100

    def total(self, percent=0):
        return self.subtotal() - self.discount(percent)
