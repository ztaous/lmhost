from checklib import fail, run

if run("-m", "unittest", "-q", "test_textutil").returncode:
    fail("tests fail")
r = run("-c", "from textutil import slugify; print(slugify('Python 3.15 -- Released!'))")
if r.stdout.strip() != "python-3-15-released":
    fail(f"hidden case: {r.stdout.strip()} {r.stderr.strip()[-200:]}")
