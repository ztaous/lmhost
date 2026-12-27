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
    due: date | None = None

    def overdue(self):
        return not self.done and self.due is not None and self.due < today()

    def to_dict(self):
        data = asdict(self)
        data["due"] = self.due.isoformat() if self.due else None
        return data

    @classmethod
    def from_dict(cls, data):
        data = dict(data)
        if data.get("due"):
            data["due"] = date.fromisoformat(data["due"])
        return cls(**data)
