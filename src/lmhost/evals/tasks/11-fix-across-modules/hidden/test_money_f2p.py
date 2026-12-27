import unittest

from shop.cart import Cart
from shop.money import to_cents


class Hidden(unittest.TestCase):
    def test_prices_that_floats_get_wrong(self):
        for text, cents in (("0.29", 29), ("1.15", 115), ("4.35", 435), ("8.20", 820)):
            self.assertEqual(to_cents(text), cents, text)

    def test_discount_halves_round_up(self):
        cart = Cart()
        cart.add("a", "0.30")
        self.assertEqual(cart.discount(5), 2)
        cart = Cart()
        cart.add("b", "2.70")
        self.assertEqual(cart.discount(5), 14)
        self.assertEqual(cart.total(5), 256)
