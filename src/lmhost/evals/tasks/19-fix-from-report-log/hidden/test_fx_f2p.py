import unittest

from fx import rates
from fx.convert import convert


def clear_caches():
    for function in (rates.rate, rates.day_rates):
        getattr(function, "clear", lambda: None)()


class Hidden(unittest.TestCase):
    def setUp(self):
        clear_caches()

    def test_rates_per_pair(self):
        self.assertEqual(convert(100000, "EUR", "USD", "2026-12-01"), 108500)
        self.assertEqual(convert(100000, "GBP", "USD", "2026-12-01"), 127000)
        self.assertEqual(convert(100000, "GBP", "USD", "2026-12-02"), 126500)
        self.assertEqual(convert(15120, "JPY", "USD", "2026-12-01"), 100)
