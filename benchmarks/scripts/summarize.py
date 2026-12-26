"""Compare llama-bench JSONL results across backends as a Markdown table.

Usage: python3 benchmarks/scripts/summarize.py benchmarks/results/<study>/*.jsonl

Rows with the same model, test, flash attention, KV cache type, ubatch and
--n-cpu-moe merge across files. Runs with RAM held by benchmarks/scripts/moe-sweep.py
--hold-gib get their own test name. Rows that overflowed VRAM (marked
"spilled") are left out, and their count goes to stderr. Generation (tg) rows
merge across ubatch values. A cell shows "mean ± stddev" for one result and
"min–max" of the result means when several results merge.
"""

import json
import sys
from collections import defaultdict

FA = {-1: "auto", 0: "off", 1: "on"}


def test_name(r):
    if r["n_prompt"] and r["n_gen"]:
        name = f"pp{r['n_prompt']}+tg{r['n_gen']}"
    elif r["n_prompt"]:
        name = f"pp{r['n_prompt']}"
    else:
        name = f"tg{r['n_gen']}"
    name += f" @d{r['n_depth']}" if r["n_depth"] else ""
    return name + (f" hold{r['hold_gib']}GiB" if r.get("hold_gib") else "")


def cell(runs):
    if not runs:
        return "-"
    if len(runs) == 1:
        return f"{runs[0][0]:.1f} ± {runs[0][1]:.1f}"
    means = [mean for mean, _ in runs]
    return f"{min(means):.1f}–{max(means):.1f}"


def main(paths):
    rows = defaultdict(lambda: defaultdict(list))
    order = {}
    backends = []
    spilled = 0
    for path in paths:
        with open(path) as f:
            for line in f:
                if not line.strip():
                    continue
                r = json.loads(line)
                if r.get("spilled"):
                    spilled += 1
                    continue
                backend = r["backends"]
                if backend not in backends:
                    backends.append(backend)
                is_tg = not r["n_prompt"]
                fa = FA.get(r["flash_attn"], r["flash_attn"])
                ubatch = None if is_tg else r["n_ubatch"]
                cpu_moe = r["n_cpu_moe"]
                key = (r["model_type"], test_name(r), fa, r["type_k"], ubatch, cpu_moe)
                order[key] = (
                    r["model_type"],
                    is_tg,
                    r["n_depth"],
                    r["n_prompt"],
                    fa,
                    r["type_k"],
                    ubatch or 0,
                    -cpu_moe,
                )
                rows[key][backend].append((r["avg_ts"], r["stddev_ts"]))

    header = " | ".join(f"{b} tok/s" for b in backends)
    print(f"| model | test | fa | kv | ubatch | cpu moe | {header} |")
    print("|---|---|---|---|---|---|" + "---|" * len(backends))
    for key in sorted(rows, key=order.get):
        model, test, fa, kv, ubatch, cpu_moe = key
        cells = [cell(rows[key].get(b)) for b in backends]
        print(f"| {model} | {test} | {fa} | {kv} | {ubatch or '-'} | {cpu_moe} | " + " | ".join(cells) + " |")
    if spilled:
        print(f"left out {spilled} spilled rows", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1:])
