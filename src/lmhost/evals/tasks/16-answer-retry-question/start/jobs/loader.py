"""Read jobs.toml into Job objects."""

import tomllib
from dataclasses import dataclass

from .defaults import DEFAULTS
from .limits import MAX_BACKOFF_SECONDS, MAX_RETRIES


@dataclass(frozen=True)
class Job:
    name: str
    schedule: str
    retries: int
    backoff_seconds: int


def load(path):
    with open(path, "rb") as f:
        data = tomllib.load(f)
    base = DEFAULTS | data.get("defaults", {})
    jobs = []
    for name, table in data.get("jobs", {}).items():
        merged = base | table
        jobs.append(
            Job(
                name=name,
                schedule=merged["schedule"],
                retries=min(merged["retries"], MAX_RETRIES),
                backoff_seconds=min(merged["backoff_seconds"], MAX_BACKOFF_SECONDS),
            )
        )
    return jobs
