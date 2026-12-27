import subprocess
import tempfile
from pathlib import Path

from checklib import fail, repo


def pack(*args):
    return subprocess.run(["bash", str(repo / "pack.sh"), *args], capture_output=True, text=True, timeout=60)


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    src = tmp / "My Files"
    (src / "sub dir").mkdir(parents=True)
    (src / "a.txt").write_text("a")
    (src / "sub dir" / "b c.txt").write_text("b")
    out = tmp / "back ups"
    r = pack(str(src), str(out))
    archive = out / "My Files.tar.gz"
    if r.returncode or r.stdout.strip() != str(archive) or not archive.exists():
        fail(f"folder with spaces: exit {r.returncode}, printed {r.stdout.strip()!r}, {r.stderr.strip()[-200:]}")
    listing = subprocess.run(["tar", "-tzf", str(archive)], capture_output=True, text=True).stdout.split()
    if "My" not in " ".join(listing) or not any(n.endswith("c.txt") for n in listing):
        fail(f"archive contents: {listing}")
    sums = subprocess.run(["sha256sum", "-c", "My Files.tar.gz.sha256"], cwd=out, capture_output=True, text=True)
    if sums.returncode:
        fail(f"checksum file: {sums.stdout.strip()} {sums.stderr.strip()}")
    empty = tmp / "empty out"
    r = pack(str(tmp / "missing"), str(empty))
    left = sorted(p.name for p in empty.iterdir()) if empty.exists() else []
    if r.returncode == 0 or left:
        fail(f"missing source: exit {r.returncode}, left in the output folder: {left}")
