import unittest
from unittest import mock

from fx import rates, sources


def clear_caches():
    for function in (rates.rate, rates.day_rates):
        getattr(function, "clear", lambda: None)()


class Keep(unittest.TestCase):
    def test_each_day_is_read_once(self):
        clear_caches()
        with mock.patch.object(rates, "read_rates", wraps=sources.read_rates) as read:
            for _ in range(3):
                rates.rate("2026-12-01", "EUR", "USD")
                rates.rate("2026-12-02", "EUR", "USD")
        self.assertEqual(read.call_count, 2)

    def test_same_currency(self):
        clear_caches()
        self.assertEqual(rates.rate("2026-12-01", "SEK", "SEK"), 1)

    def test_unknown_pair(self):
        clear_caches()
        with self.assertRaises(LookupError):
            rates.rate("2026-12-02", "SEK", "USD")
