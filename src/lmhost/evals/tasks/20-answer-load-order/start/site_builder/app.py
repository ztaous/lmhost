"""Build the site: python3 -m site_builder build"""

import sys
import tomllib

from .loader import discover, enabled, load_order


def settings():
    with open("settings.toml", "rb") as f:
        return tomllib.load(f)


def plugins():
    config = settings()
    found = discover("plugins")
    for name, change in config.get("overrides", {}).items():
        if name in found:
            found[name] |= change
    return load_order(enabled(found, config))


def main(argv):
    if argv != ["build"]:
        print("usage: python3 -m site_builder build", file=sys.stderr)
        return 2
    raise NotImplementedError("building is not part of this exercise")
