from checklib import fail, run

probe = "from paging import page; r = list(range(10)); print(page(r, 0, 3), page(r, 3, 3), page(r, 4, 3))"
r = run("-c", probe)
if r.stdout.strip() != "[0, 1, 2] [9] []":
    fail(f"page results: {r.stdout.strip()} {r.stderr.strip()[-200:]}")
