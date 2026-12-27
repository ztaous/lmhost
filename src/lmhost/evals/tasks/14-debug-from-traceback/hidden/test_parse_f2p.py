import unittest

from ledger.parse import parse_amount


class Hidden(unittest.TestCase):
    def test_euro_style(self):
        self.assertEqual(parse_amount("-1.234,50", "EUR"), -123450)
        self.assertEqual(parse_amount("12,80", "EUR"), 1280)
        self.assertEqual(parse_amount("1.000.000,01", "EUR"), 100000001)
