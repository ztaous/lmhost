import unittest

from shop.cart import Cart
from shop.money import format_cents
from shop.receipt import receipt


class Keep(unittest.TestCase):
    def test_format(self):
        self.assertEqual([format_cents(c) for c in (0, 5, 150, -1999)], ["0.00", "0.05", "1.50", "-19.99"])

    def test_quantity_must_be_positive(self):
        with self.assertRaises(ValueError):
            Cart().add("x", "1.00", 0)

    def test_receipt_layout(self):
        cart = Cart()
        cart.add("tea", "4.00", 2)
        self.assertEqual(
            receipt(cart),
            "tea                   2 x     4.00\nsubtotal                      8.00\ntotal                         8.00",
        )
