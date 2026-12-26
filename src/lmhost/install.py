"""Install the tool from a repo checkout: python3 -m lmhost.install (run by install.sh)."""

import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from . import config, paths, service
from .config import ConfigError

PACKAGE = Path(__file__).resolve().parent
WRAPPER = """#!/usr/bin/python3 -s
import sys
sys.path.insert(0, {app!r})
from lmhost.cli import main
sys.exit(main())
"""


def tree_hash(root):
    digest = hashlib.sha256()
    for path in sorted(p for p in Path(root).rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        digest.update(str(path.relative_to(root)).encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def install_info():
    try:
        return json.loads((paths.APP / "install.json").read_text())
    except (OSError, ValueError):
        return None


def stale_install():
    """Why the installed tool differs from its repo checkout, or None."""
    info = install_info()
    if info is None:
        return "the tool is not installed"
    source = Path(info["repo"]) / "src" / "lmhost"
    if source.is_dir() and tree_hash(source) != info["files"]:
        return f"the repo at {info['repo']} has changes that are not installed"
    return None


def main():
    repo = PACKAGE.parents[1]
    commit = (
        subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"], capture_output=True, text=True
        ).stdout.strip()
        or None
    )
    new, old = paths.DATA / "app.new", paths.DATA / "app.old"
    shutil.rmtree(new, ignore_errors=True)
    shutil.copytree(PACKAGE, new / "lmhost", ignore=shutil.ignore_patterns("__pycache__"))
    info = {
        "repo": str(repo),
        "commit": commit,
        "files": tree_hash(PACKAGE),
        "installed": datetime.now().isoformat(timespec="seconds"),
    }
    (new / "install.json").write_text(json.dumps(info, indent=1) + "\n")
    shutil.rmtree(old, ignore_errors=True)
    if paths.APP.exists():
        paths.APP.rename(old)
    new.rename(paths.APP)
    shutil.rmtree(old, ignore_errors=True)

    paths.BIN.parent.mkdir(parents=True, exist_ok=True)
    tmp = paths.BIN.with_name(".lmhost.new")
    tmp.write_text(WRAPPER.format(app=str(paths.APP)))
    tmp.chmod(0o755)
    tmp.replace(paths.BIN)
    print(f"installed {paths.BIN} from {repo} (commit {commit})")
    try:
        cfg = config.load()
    except ConfigError as e:
        print(
            f"{e}\nThe service is not updated: fix the settings, then run ./install.sh again.",
            file=sys.stderr,
        )
        return 1
    service.install(cfg)
    print(f"service: listening on {cfg['service']['listen']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
