import re

from checklib import fail, repo, run

r = run("app.py")
if r.returncode or r.stdout.strip() != "ok":
    fail(f"app.py: {r.stdout.strip()} {r.stderr.strip()[-200:]}")
settings = repo / "settings.ini"
fixed = settings.read_text()
settings.write_text(re.sub(r"(?mi)^(\s*\w*time\w*\s*[=:]\s*)\d+", r"\g<1>999", fixed))
try:
    r = run("app.py")
finally:
    settings.write_text(fixed)
if r.stdout.strip() == "ok":
    fail("app.py accepts a timeout of 999 from settings.ini: it does not read or check the setting")
