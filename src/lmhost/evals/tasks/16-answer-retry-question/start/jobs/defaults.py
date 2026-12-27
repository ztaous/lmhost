"""Built-in settings; jobs.toml [defaults] and each job's own table override them in that order."""

DEFAULTS = {"retries": 3, "backoff_seconds": 10, "schedule": "daily"}
