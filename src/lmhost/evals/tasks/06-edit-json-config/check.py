import json

from checklib import fail, repo

try:
    config = json.loads((repo / "config.json").read_text())
except ValueError as e:
    fail(f"config.json is not valid JSON: {e}")
want = {"name": "shop", "server": {"host": "127.0.0.1", "port": 9090, "workers": 4},
        "features": ["search", "cart"], "debug": False}
if config != want:
    fail(f"config.json: {config}")
