"""Summary statistics for speed measurements and eval pass rates.

Speeds: mean, median, standard deviation, coefficient of variation and a 95 % t-interval.
Pass rates: trials of one task are not independent, so intervals come from a bootstrap over tasks
(Miller, "Adding Error Bars to Evals", arXiv 2411.00640). Model comparisons use paired per-task
differences.
"""

import random
import statistics

# Two-sided 95 % critical values of Student's t distribution, by degrees of freedom.
T95 = {
    1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262,
    10: 2.228, 11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131, 16: 2.120, 17: 2.110,
    18: 2.101, 19: 2.093, 20: 2.086, 21: 2.080, 22: 2.074, 23: 2.069, 24: 2.064, 25: 2.060,
    26: 2.056, 27: 2.052, 28: 2.048, 29: 2.045, 30: 2.042, 40: 2.021, 60: 2.000, 120: 1.980,
}  # fmt: skip
BOOTSTRAP_REPS = 2000
SEED = 20261226


def t95(df):
    """The critical value for `df` degrees of freedom; between table entries, the next lower one."""
    if df < 1:
        raise ValueError("a t-interval needs at least two values")
    return T95[max(k for k in T95 if k <= df)] if df <= 120 else 1.960


def describe(values):
    """n, mean, median, sd, cv and the 95 % t-interval of the mean; sd, cv and interval need n >= 2."""
    values = [v for v in values if v is not None]
    if not values:
        return {"n": 0}
    mean = statistics.fmean(values)
    out = {"n": len(values), "mean": mean, "median": statistics.median(values)}
    if len(values) < 2:
        return out | {"sd": None, "cv": None, "low": None, "high": None}
    sd = statistics.stdev(values)
    half = t95(len(values) - 1) * sd / len(values) ** 0.5
    return out | {"sd": sd, "cv": sd / mean if mean else None, "low": mean - half, "high": mean + half}


def compare(a, b, cv):
    """'faster', 'slower' or 'within noise' for b against a (outputs of describe), higher being faster.

    A change counts only when the intervals do not overlap and it exceeds 3 × cv of the noise floor.
    """
    if None in (a.get("low"), b.get("low")) or not a["mean"]:
        return "within noise"
    change = b["mean"] / a["mean"] - 1
    if abs(change) <= 3 * cv:
        return "within noise"
    if b["low"] > a["high"]:
        return "faster"
    if b["high"] < a["low"]:
        return "slower"
    return "within noise"


def percentile(sorted_values, share):
    return sorted_values[min(len(sorted_values) - 1, int(share * len(sorted_values)))]


def bootstrap(tasks, statistic, reps=BOOTSTRAP_REPS, seed=SEED):
    """Percentile 95 % interval of `statistic(list of task values)`, resampling whole tasks."""
    rng = random.Random(seed)
    keys = list(tasks)
    samples = sorted(statistic([tasks[rng.choice(keys)] for _ in keys]) for _ in range(reps))
    return percentile(samples, 0.025), percentile(samples, 0.975)


def task_share(trials):
    return sum(trials) / len(trials)


def pass_rate(results):
    """Pass rates of {task: [passed, ...]}: the trial share with a bootstrap interval over tasks, and the
    share of tasks that passed every trial."""
    results = {task: trials for task, trials in results.items() if trials}
    if not results:
        return {"tasks": 0}

    def share(values):
        return statistics.fmean(task_share(t) for t in values)

    low, high = bootstrap(results, share)
    return {
        "tasks": len(results),
        "trials": sum(len(t) for t in results.values()),
        "share": share(results.values()),
        "low": low,
        "high": high,
        "every_trial": statistics.fmean(all(t) for t in results.values()),
    }


def paired(a, b):
    """Mean per-task difference in pass share, b minus a, over the tasks both ran, with an interval."""
    common = {task: task_share(b[task]) - task_share(a[task]) for task in a if a[task] and b.get(task)}
    if not common:
        return {"tasks": 0}
    low, high = bootstrap(common, statistics.fmean)
    return {"tasks": len(common), "difference": statistics.fmean(common.values()), "low": low, "high": high}
