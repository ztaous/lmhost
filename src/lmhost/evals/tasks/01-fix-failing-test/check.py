from checklib import fail, require_unchanged, run

require_unchanged("test_stats.py")
if run("-m", "unittest", "-q", "test_stats").returncode:
    fail("tests fail")
r = run("-c", "from stats import median; print(median([9, 7, 8]), median([10, 1, 7, 2]))")
try:
    values = [float(v) for v in r.stdout.split()]
except ValueError:
    values = None
if values != [8, 4.5]:
    fail(f"hidden cases: {r.stdout.strip()} {r.stderr.strip()[-200:]}")
