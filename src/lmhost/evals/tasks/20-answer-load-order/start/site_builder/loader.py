"""Plugin discovery and load order."""

import tomllib
from pathlib import Path


def discover(folder):
    """Plugin manifests: plugins/*/plugin.toml with name, priority (default 50) and requires."""
    found = {}
    for manifest in sorted(Path(folder).glob("*/plugin.toml")):
        data = tomllib.loads(manifest.read_text())
        found[data["name"]] = {"priority": data.get("priority", 50), "requires": data.get("requires", [])}
    return found


def enabled(plugins, settings):
    """Drop disabled plugins and, repeatedly, plugins whose requirements are missing."""
    left = {n: p for n, p in plugins.items() if n not in settings.get("disabled", [])}
    while True:
        missing = [n for n, p in left.items() if any(r not in left for r in p["requires"])]
        if not missing:
            return left
        for name in missing:
            del left[name]


def load_order(plugins):
    """A plugin loads after everything it requires. Among plugins whose requirements are loaded, the
    lowest priority number goes first; equal priorities go by name."""
    order, done = [], set()
    while len(order) < len(plugins):
        ready = [n for n, p in plugins.items() if n not in done and all(r in done for r in p["requires"])]
        if not ready:
            raise ValueError("circular requirements")
        name = min(ready, key=lambda n: (plugins[n]["priority"], n))
        order.append(name)
        done.add(name)
    return order
