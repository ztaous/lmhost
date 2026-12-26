from checklib import fail, run

probe = """
from users import make_user
assert make_user(" Ana ", 30) == {"name": "Ana", "age": 30}
assert make_user("Bo", 0)["age"] == 0 and make_user("Cy", 150)["age"] == 150
for name, age in (("", 5), ("   ", 5), ("Ana", -1), ("Ana", 151), ("Ana", "30"), ("Ana", 3.5)):
    try:
        make_user(name, age)
    except ValueError:
        continue
    raise SystemExit(f"no ValueError for {name!r}, {age!r}")
print("ok")
"""
r = run("-c", probe)
if r.stdout.strip() != "ok":
    fail(f"{r.stdout.strip()} {r.stderr.strip()[-300:]}")
