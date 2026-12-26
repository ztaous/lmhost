"""The OpenCode coding suite against the service, compared with the last run.

Usage (from the repo, with PYTHONPATH=src): python3 -m lmhost.evals [--think] [options]
"""

import argparse
import sys

from .. import builds, config, opencode
from ..builds import LlmError
from . import runner


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m lmhost.evals", description=__doc__.splitlines()[0])
    ap.add_argument("--think", action="store_true", help="use the model with thinking on")
    ap.add_argument("--repeat", type=int, default=1, help="suite runs")
    ap.add_argument("--tasks", type=lambda s: s.split(","), help="task numbers, such as 01,04")
    ap.add_argument("--time-limit", type=int, default=900, help="seconds for each task")
    ap.add_argument("--verify", action="store_true", help="check that each task's check works, no model")
    ap.add_argument("--sandbox-test", action="store_true", help="check the sandbox")
    ap.add_argument("--summary", nargs="+", metavar="FILE", help="summarize saved result files")
    args = ap.parse_args(argv)
    if args.summary:
        return runner.summary(args.summary)
    if args.verify:
        return runner.verify(args.tasks)
    cfg = config.load()
    if args.sandbox_test:
        return runner.sandbox_test(cfg["service"]["listen"])
    chosen = config.selected(cfg)
    name, engine, thinking = chosen["name"], chosen["engine"], chosen["thinking"]
    if args.think and not thinking:
        raise LlmError(
            f"the model has no thinking switch (models.{chosen['id']}.thinking is false): run without --think"
        )
    mode = "think" if args.think else "nothink" if thinking else "default"
    model = f"{opencode.KEY}/{name}" + ("-nothink" if mode == "nothink" else "")
    label = f"{engine}-{name}-{mode}"
    previous = builds.latest(runner.RESULTS.glob(f"*-{label}.jsonl"))
    build = builds.require_current(engine).name
    out = runner.run_suite(cfg, label, model, f"{engine} {build}", args.repeat, args.tasks, args.time_limit)
    print(f"\nresults: {out}" + ("; the first row is the previous run" if previous else ""))
    runner.summary([p for p in (previous, out) if p])
    return 0


if __name__ == "__main__":
    from ..cli import guarded

    sys.exit(guarded("evals", main))
