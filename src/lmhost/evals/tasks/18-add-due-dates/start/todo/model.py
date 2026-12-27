"""To-do items."""

import os
from dataclasses import asdict, dataclass
from datetime import date


def today():
    """Today's date; TODO_TODAY=YYYY-MM-DD overrides it."""
    fixed = os.environ.get("TODO_TODAY")
    return date.fromisoformat(fixed) if fixed else date.today()


@dataclass
class Item:
    id: int
    text: str
    done: bool = False

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        return cls(**data)
