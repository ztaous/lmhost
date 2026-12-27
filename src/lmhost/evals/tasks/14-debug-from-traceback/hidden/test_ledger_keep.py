import unittest
from datetime import date

from ledger.parse import parse_amount, parse_date
from ledger.report import monthly_summary
from ledger.model import Entry


class Keep(unittest.TestCase):
    def test_us_style(self):
        self.assertEqual(parse_amount("-1,450.00", "USD"), -145000)
        self.assertEqual(parse_amount("0.05", "USD"), 5)
        self.assertEqual(parse_amount("1,000,000.5", "GBP"), 100000050)

    def test_dates_and_report(self):
        self.assertEqual(parse_date(" 2026-02-28 "), date(2026, 2, 28))
        entries = [Entry(date(2026, 1, 2), "a", -500, "USD", "zoo"), Entry(date(2026, 1, 3), "b", -100, "USD", "health")]
        self.assertEqual(monthly_summary(entries), "2026-01\n  USD health            -1.00\n  USD zoo               -5.00")
