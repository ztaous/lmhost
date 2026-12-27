"""Tables from result files.

Usage (from the repo, with PYTHONPATH=src):
  python3 -m lmhost.report <study folder or name>    print the study's tables in Markdown
  python3 -m lmhost.report --docs                    refresh the report tables in docs/benchmarks.md

A study folder holds speed-test files from `python3 -m lmhost.study`, eval result files, or both. In
the speed table each block's mean is one value: the median, the 95 % interval of the mean and the change
against the first variant are over blocks. The eval table gives each file's pass rate. In
docs/benchmarks.md a table between `<!-- report <folder> -->` and `<!-- end report -->` is the output for
that folder, so --docs and the unit tests keep it in step with the results.
"""

import argparse
import re
import statistics
import sys
from pathlib import Path

from . import paths, results, stats
from .evals import runner

REPO = paths.REPO
RESULTS = REPO / "benchmarks" / "results"
DOC = REPO / "docs" / "benchmarks.md"
METRICS = [
    ("gen", "tg_ts", "Generation tok/s", True),
    ("pp4096", "pp_ts", "Prompt tok/s, 4,096 tokens", True),
    ("depth", "pp_ts", "Prompt tok/s, full context", True),
    ("depth", "tg_ts", "Generation tok/s, full context", True),
    ("turns", "ttft_s", "First token s, later turns", False),
]
BLOCK = re.compile(r"(<!-- report (\S+) -->\n)(.*?)(<!-- end report -->)", re.S)


def values(rows, test, key):
    return [
        r[key]
        for r in rows
        if r.get("test") == test
        and "error" not in r
        and r.get(key) is not None
        and not (test == "turns" and r.get("prompt") == "turn 1")
    ]


def verdict(a, b, higher):
    """b against a; the noise is the larger coefficient of variation of the two."""
    cv = max(a.get("cv") or 0, b.get("cv") or 0)
    found = stats.compare(a, b, cv) if higher else stats.compare(b, a, cv)
    return found if min(a.get("n") or 0, b.get("n") or 0) >= 2 else "-"


def number(x):
    return "-" if x is None else f"{x:,.2f}" if abs(x) < 10 else f"{x:,.0f}" if abs(x) >= 100 else f"{x:.1f}"


def interval(d):
    return "-" if d.get("low") is None else f"{number(d['low'])} to {number(d['high'])}"


def terminal(rows, previous=None):
    """Lines for the terminal: each metric's median, 95 % interval and n, and the change against the
    previous run."""
    lines = [f"{'':<31}{'median':>8}  {'95 % interval':<17}{'n':>3}  " + ("vs previous" if previous else "")]
    for test, key, name, higher in METRICS:
        now = stats.describe(values(rows, test, key))
        if not now["n"]:
            continue
        change = verdict(stats.describe(values(previous, test, key)), now, higher) if previous else ""
        lines.append(
            f"{name:<31}{number(now['median']):>8}  {interval(now):<17}{now['n']:>3}  {change}".rstrip()
        )
    for test in ("needle", "tools"):
        found = [r["found"] for r in rows if r.get("test") == test and "found" in r]
        if found:
            lines.append(f"{test.capitalize() + ' correct':<31}{f'{sum(found)}/{len(found)}':>8}")
    return lines


def block_means(rows, test, key):
    blocks = {}
    for r in rows:
        blocks.setdefault(r.get("block"), []).append(r)
    means = [statistics.fmean(v) for b in sorted(blocks, key=str) if (v := values(blocks[b], test, key))]
    return stats.describe(means)


def speed_table(variants):
    """variants: {label: rows}, in study order."""
    first = next(iter(variants))
    lines = [
        f"| Metric | Variant | Median | 95 % interval | Blocks | Against {first} |",
        "|---|---|--:|---|--:|---|",
    ]
    for test, key, name, higher in METRICS:
        base = block_means(variants[first], test, key)
        for label, rows in variants.items():
            d = block_means(rows, test, key)
            if d["n"]:
                change = "-" if label == first else verdict(base, d, higher)
                lines.append(
                    f"| {name} | {label} | {number(d['median'])} | {interval(d)} | {d['n']} | {change} |"
                )
    return lines


def resource_table(variants):
    lines = [
        "| Variant | Peak VRAM MiB | Lowest free RAM MiB | Disk reads MiB per block | Needle | Tools |",
        "|---|--:|--:|--:|--:|--:|",
    ]
    for label, rows in variants.items():
        good = [r for r in rows if "error" not in r]
        blocks = {}
        for r in good:
            blocks[r.get("block")] = blocks.get(r.get("block"), 0) + r.get("disk_read_mib", 0)
        cells = [
            max((r["peak_vram_mib"] for r in good if "peak_vram_mib" in r), default=0),
            min((r["min_avail_mib"] for r in good if "min_avail_mib" in r), default=0),
            round(statistics.fmean(blocks.values())) if blocks else 0,
        ]
        found = []
        for test in ("needle", "tools"):
            hits = [r["found"] for r in good if r.get("test") == test and "found" in r]
            found.append(f"{sum(hits)}/{len(hits)}" if hits else "-")
        lines.append(f"| {label} | " + " | ".join(f"{c:,}" for c in cells) + " | " + " | ".join(found) + " |")
    return lines


def other_table(variants):
    """The other program next to the engine: re-access times of its held memory, its CPU throughput,
    and processes the kernel killed for lack of memory."""
    lines = [
        "| Variant | Re-access median s | Re-access p95 s | CPU load Mops/s | OOM kills |",
        "|---|--:|--:|--:|--:|",
    ]
    for label, rows in variants.items():

        def median(test, key):
            found = [r[key] for r in rows if r.get("test") == test and key in r]
            return "-" if not found else number(statistics.median(found))

        kills = sum(r["count"] for r in rows if r.get("test") == "oom_kill")
        cells = [median("probe", "median_s"), median("probe", "p95_s"), median("cpu_load", "mops"), kills]
        lines.append(f"| {label} | " + " | ".join(str(c) for c in cells) + " |")
    return lines


def eval_table(files):
    lines = ["| Run | Tasks | Trials | Passed | 95 % interval | Every trial |", "|---|--:|--:|--:|---|--:|"]
    for path in files:
        manifest, rows = results.read(path)
        rate = stats.pass_rate(runner.by_task(rows))
        label = (manifest or {}).get("label") or path.stem
        spread = (
            f"{runner.percent(rate['low'])} to {runner.percent(rate['high'])}" if rate["tasks"] > 1 else "-"
        )
        lines.append(
            f"| {label} | {rate['tasks']} | {rate['trials']} | {runner.percent(rate['share'])} |"
            f" {spread} | {round(rate['every_trial'] * rate['tasks'])} |"
        )
    return lines


def tables(folder):
    """The Markdown tables for a results folder."""
    variants, evals = {}, []
    for path in sorted(Path(folder).glob("*.jsonl")):
        manifest, rows = results.read(path)
        if rows and "passed" in rows[0]:
            evals.append(path)
        elif (manifest or {}).get("variant"):
            variants.setdefault(manifest["variant"], []).extend(rows)
    parts = []
    if variants:
        parts += [speed_table(variants), resource_table(variants)]
        if any(r.get("test") in ("probe", "cpu_load") for rows in variants.values() for r in rows):
            parts.append(other_table(variants))
    if evals:
        parts.append(eval_table(evals))
    return "\n\n".join("\n".join(p) for p in parts) + "\n"


def refresh(text):
    """text with each report block replaced by the current tables of its folder."""
    return BLOCK.sub(lambda m: m[1] + tables(REPO / m[2]) + m[4], text)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m lmhost.report", description=__doc__.splitlines()[0])
    ap.add_argument("study", nargs="?", help="results folder, or a folder name in benchmarks/results")
    ap.add_argument("--docs", action="store_true", help="refresh the report tables in docs/benchmarks.md")
    args = ap.parse_args(argv)
    if args.docs:
        DOC.write_text(refresh(DOC.read_text()))
        return 0
    if not args.study:
        ap.error("name a study, or use --docs")
    folder = Path(args.study) if Path(args.study).is_dir() else RESULTS / args.study
    if not folder.is_dir():
        ap.error(f"no results folder {folder}")
    print(tables(folder), end="")
    return 0


if __name__ == "__main__":
    from .cli import guarded

    sys.exit(guarded("report", main))
