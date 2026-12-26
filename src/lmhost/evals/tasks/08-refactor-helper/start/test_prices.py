import unittest

from prices import item_price, shipping_price, total_price


class PricesTest(unittest.TestCase):
    def test_item(self):
        self.assertEqual(item_price(10), 12.0)

    def test_shipping(self):
        self.assertEqual(shipping_price(2), 8.4)

    def test_total(self):
        self.assertEqual(total_price([1.25, 2.5]), 4.5)


if __name__ == "__main__":
    unittest.main()
