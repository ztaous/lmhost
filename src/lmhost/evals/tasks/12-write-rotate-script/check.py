import os
import subprocess
import tempfile
from pathlib import Path

from checklib import fail, repo

script = repo / "rotate.sh"
if not script.exists():
    fail("no rotate.sh")


def rotate(*args):
    return subprocess.run(["bash", str(script), *args], capture_output=True, text=True, timeout=30)


with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp) / "backups"
    folder.mkdir()
    names = ["day 1.tar.gz", "day2.tar.gz", "day 3.tar.gz", "day4.tar.gz", "day5.tar.gz"]
    for age, name in enumerate(reversed(names)):
        (folder / name).write_text(name)
        os.utime(folder / name, (1_700_000_000 - age * 86400,) * 2)
    (folder / "notes.txt").write_text("keep")
    (folder / "old.tar").write_text("keep")
    (folder / "sub").mkdir()
    (folder / "sub" / "x.tar.gz").write_text("keep")
    os.utime(folder / "sub" / "x.tar.gz", (1,) * 2)
    r = rotate(str(folder), "2")
    if r.returncode:
        fail(f"rotate.sh DIR 2: exit {r.returncode}: {r.stderr.strip()[-200:]}")
    if r.stdout.splitlines() != ["day 1.tar.gz", "day2.tar.gz", "day 3.tar.gz"]:
        fail(f"printed names: {r.stdout.splitlines()}")
    left = sorted(p.name for p in folder.iterdir())
    if left != ["day4.tar.gz", "day5.tar.gz", "notes.txt", "old.tar", "sub"] or not (folder / "sub/x.tar.gz").exists():
        fail(f"files left: {left}")
    r = rotate(str(folder), "5")
    if r.returncode or r.stdout or len(list(folder.glob("*.tar.gz"))) != 2:
        fail(f"KEEP above the number of backups: exit {r.returncode}, printed {r.stdout!r}")
    for args in ([str(folder)], [str(folder), "0"], [str(folder), "two"], [str(folder / "missing"), "1"]):
        r = rotate(*args)
        if r.returncode != 2 or not r.stderr.strip() or r.stdout:
            fail(f"rotate.sh {' '.join(args)}: exit {r.returncode}, stderr {r.stderr.strip()!r}")
    if len(list(folder.glob("*.tar.gz"))) != 2:
        fail("a wrong call deleted files")
