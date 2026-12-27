"""The to-do list file: JSON, in TODO_FILE or ./todo.json."""

import json
import os
from pathlib import Path

from .model import Item


def path():
    return Path(os.environ.get("TODO_FILE", "todo.json"))


def load():
    if not path().exists():
        return []
    return [Item.from_dict(d) for d in json.loads(path().read_text())]


def save(items):
    path().write_text(json.dumps([i.to_dict() for i in items], indent=2) + "\n")
