"""Release lookup with `git ls-remote`: no account or API key."""

import re
import subprocess

from .builds import REPOS, LlmError

PATTERNS = {"llama": re.compile(r"^b(\d+)$"), "strata": re.compile(r"^v(\d+(?:\.\d+)+)$")}


def tags(ls_remote_output):
    return [line.split("refs/tags/", 1)[1] for line in ls_remote_output.splitlines() if "refs/tags/" in line]


def version(engine, tag):
    match = PATTERNS[engine].match(tag)
    return tuple(int(part) for part in match.group(1).split(".")) if match else None


def newest(engine, names):
    releases = [name for name in names if version(engine, name)]
    return max(releases, key=lambda name: version(engine, name), default=None)


def latest(engine):
    try:
        out = subprocess.run(
            ["git", "ls-remote", "--tags", "--refs", REPOS[engine]],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        ).stdout
    except (subprocess.SubprocessError, OSError) as e:
        raise LlmError(f"cannot list {engine} releases: {e}") from None
    found = newest(engine, tags(out))
    if found is None:
        raise LlmError(f"no {engine} release tags found at {REPOS[engine]}")
    return found


def is_newer(engine, tag, than):
    return (version(engine, tag) or ()) > (version(engine, than) or ())
