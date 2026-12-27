import unittest

from shop.cart import Cart


class CartTest(unittest.TestCase):
    def test_total_of_common_prices(self):
        cart = Cart()
        cart.add("notebook", "19.99", 3)
        cart.add("pen", "0.57")
        self.assertEqual(cart.total(), 6054)

    def test_discount_rounds_to_the_nearest_cent(self):
        cart = Cart()
        cart.add("lamp", "10.10")
        self.assertEqual(cart.discount(15), 152)
        self.assertEqual(cart.total(15), 858)


if __name__ == "__main__":
    unittest.main()
