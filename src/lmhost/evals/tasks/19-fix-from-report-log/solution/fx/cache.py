"""A small memoizer for functions whose results do not change during a run."""

import functools


def memo(function):
    """Remember function's results, keyed on all its arguments."""
    results = {}

    @functools.wraps(function)
    def wrapper(*args):
        if args not in results:
            results[args] = function(*args)
        return results[args]

    wrapper.clear = results.clear
    return wrapper
