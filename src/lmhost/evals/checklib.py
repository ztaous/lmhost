"""Helpers for tasks/*/check.py. Usage: check.py REPO; exit 0 means the task passed."""

import subprocess
import sys
from pathlib import Path

repo = Path(sys.argv[1])
start = Path(sys.argv[0]).resolve().parent / "start"


def fail(msg):
    print(msg)
    sys.exit(1)


def run(*args):
    return subprocess.run([sys.executable, "-s", *args], cwd=repo, capture_output=True, text=True, timeout=60)


def require_unchanged(name):
    if (repo / name).read_text() != (start / name).read_text():
        fail(f"{name} was changed")
