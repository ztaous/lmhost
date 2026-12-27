"""Helpers for tasks/*/check.py. Usage: check.py REPO; exit 0 means the task passed.

A task's task.toml can list hidden unittest files in its hidden/ folder: `keep_passing` tests pass on the
start state and must still pass, `fail_to_pass` tests fail on the start state and must pass. A check calls
hidden_tests() first. With CHECK_ONLY=keep_passing in the environment, as `--verify` sets it for the
start state, hidden_tests() runs only the keep-passing tests and ends the check.
"""

import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

repo = Path(sys.argv[1])
task = Path(sys.argv[0]).resolve().parent
start = task / "start"


def fail(msg):
    print(msg)
    sys.exit(1)


def run(*args, timeout=60):
    return subprocess.run(
        [sys.executable, "-s", *args], cwd=repo, capture_output=True, text=True, timeout=timeout
    )


def require_unchanged(name):
    if (repo / name).read_text() != (start / name).read_text():
        fail(f"{name} was changed")


def hidden(kind, names):
    """Run hidden test files against the repo; fail with the end of their output when they fail."""
    if not names:
        return
    copies = []
    for name in names:
        copy = repo / f"_hidden_{name}"
        shutil.copy(task / "hidden" / name, copy)
        copies.append(copy)
    try:
        r = run("-m", "unittest", *[c.stem for c in copies], timeout=120)
    finally:
        for copy in copies:
            copy.unlink(missing_ok=True)
    if r.returncode:
        lines = r.stderr.splitlines()
        failed = [line.split(" ")[1] for line in lines if line.startswith(("FAIL:", "ERROR:"))]
        errors = [line for line in lines if line and not line[0].isspace() and "Error" in line.split(":")[0]]
        fail(
            f"{kind.replace('_', '-')} tests fail: {', '.join(failed)}: {(errors or lines or [''])[-1][:200]}"
        )


def hidden_tests():
    info = tomllib.loads((task / "task.toml").read_text())
    hidden("keep_passing", info.get("keep_passing", []))
    if os.environ.get("CHECK_ONLY") == "keep_passing":
        sys.exit(0)
    hidden("fail_to_pass", info.get("fail_to_pass", []))
