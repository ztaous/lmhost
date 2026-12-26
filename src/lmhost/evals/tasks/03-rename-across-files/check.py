from checklib import fail, repo, run

for path in repo.glob("*.py"):
    if "calc_area" in path.read_text():
        fail(f"calc_area still in {path.name}")
if "def rectangle_area(" not in (repo / "geometry.py").read_text():
    fail("geometry.py does not define rectangle_area")
for name in ("report.py", "main.py"):
    if "rectangle_area(" not in (repo / name).read_text():
        fail(f"{name} does not call rectangle_area")
r = run("main.py")
if r.stdout != "kitchen: 12 m2\nhall: 10 m2\ntotal: 22\n":
    fail(f"main.py output: {r.stdout!r} {r.stderr.strip()[-200:]}")
