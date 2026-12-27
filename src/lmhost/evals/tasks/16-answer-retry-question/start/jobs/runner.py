"""Run a job with retries."""

import time


def run(job, work, sleep=time.sleep):
    """Call work() until it succeeds: the first attempt, then up to job.retries more after failures."""
    attempts = 1 + job.retries
    for attempt in range(1, attempts + 1):
        try:
            return work()
        except Exception:
            if attempt == attempts:
                raise
            sleep(min(job.backoff_seconds * 2 ** (attempt - 1), 600))
