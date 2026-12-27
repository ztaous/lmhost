"""A small memoizer for functions whose results do not change during a run."""

import functools


def memo(function):
    """Remember function's results, keyed on the day, which is its first argument."""
    results = {}

    @functools.wraps(function)
    def wrapper(*args):
        key = args[0]
        if key not in results:
            results[key] = function(*args)
        return results[key]

    wrapper.clear = results.clear
    return wrapper
