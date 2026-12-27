from checklib import fail, hidden_tests, run

hidden_tests()
r = run("-m", "fx.report", "invoices.csv")
expected = """CHF     3,000.00 = USD     3,389.83
EUR     3,250.00 = USD     3,530.00
GBP     3,000.00 = USD     3,804.00
JPY    45,000.00 = USD       297.62
USD       999.00 = USD       999.00"""
if r.returncode or r.stdout.strip("\n") != expected:
    fail(f"report: exit {r.returncode}\n{r.stdout[-400:]}{r.stderr[-300:]}")
