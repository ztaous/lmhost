from checklib import fail, hidden_tests, run

hidden_tests()
r = run("-m", "ledger", "summary", "data/2026-11.csv")
expected = """2026-11
  EUR groceries        -12.80
  EUR leisure       -1,279.50
  USD housing       -1,450.00
  USD groceries       -143.55
  USD transport        -25.00
  USD health           -18.20
  USD other          4,200.00"""
if r.returncode or r.stdout.strip("\n") != expected:
    fail(f"summary: exit {r.returncode}\n{r.stdout[-400:]}{r.stderr[-300:]}")
