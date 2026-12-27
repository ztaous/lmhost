# Development

lmhost is a Python package that uses only the standard library. The commands on this page run from the repository root.

## Source layout

| Path | Contents |
|---|---|
| `src/lmhost/` | The tool: command line (`cli.py`), settings, service units, builds, updates, self-test, OpenCode entry |
| `src/lmhost/bench.py` | Speed test of a running server |
| `src/lmhost/study.py`, `report.py`, `stats.py` | Studies over settings variants, their tables and statistics |
| `src/lmhost/evals/` | Coding tasks for OpenCode, with a sandboxed runner |
| `tests/` | Unit tests |
| `benchmarks/scripts/` | Scripts for `llama-bench` grids and expert-placement sweeps |
| `benchmarks/studies/` | Study files for `lmhost.study` |
| `benchmarks/results/` | Raw results behind [benchmarks](benchmarks.md) |
| `install.sh` | Installs the tool from the checkout |

## Tests and style

```sh
PYTHONPATH=src python3 -m unittest discover -s tests
ruff format --check . && ruff check .
```

The unit tests do not need a GPU, a build or a running service. Ruff uses the settings in `ruff.toml`. After a change to `src/`, `./install.sh` installs it for the service.

GitHub Actions runs both on each pull request and on each push to `main` ([`tests.yml`](../.github/workflows/tests.yml)). The unit tests run in a Fedora 43 container with Python 3.14, the oldest supported version.

## Speed test

```sh
PYTHONPATH=src python3 -m lmhost.bench [--full]
PYTHONPATH=src python3 -m lmhost.bench --summary <results.jsonl>...
```

With no arguments, the speed test measures the service at the address in the settings. For each metric it prints the median, the 95 % interval and n, and whether the change from the previous run is faster, slower or within noise; [benchmarks](benchmarks.md#method) lists what it measures. `--full` runs all tests three times. Results go to `~/.local/share/lmhost/results/bench/`.

## Evals

```sh
PYTHONPATH=src python3 -m lmhost.evals [--think] [--quick] [--repeat N] [--tiers 1,2] [--tasks 01,04]
PYTHONPATH=src python3 -m lmhost.evals --verify
PYTHONPATH=src python3 -m lmhost.evals --summary <results.jsonl>...
PYTHONPATH=src python3 -m lmhost.evals --per-task <results.jsonl>...
PYTHONPATH=src python3 -m lmhost.evals --compare <a.jsonl> <b.jsonl>
```

The evals give coding tasks to `opencode run` through the service and check each result with the task's own check. Each task runs twice by default. `--think` uses the model with thinking on. `--quick` runs tiers 1 and 2 once, as a routine check after an engine update. Results go to `~/.local/share/lmhost/results/eval/`, with the OpenCode version and hashes of the harness and of each task in the first row.

`--summary` gives the share of trials passed with a 95 % interval, and the number of tasks that passed every trial. `--per-task` prints a table of passed trials per task. `--compare` gives the difference in pass rate between two runs over the tasks they share, with a 95 % interval; a difference whose interval includes zero is not clear.

Each task runs in a new git repository inside a `bwrap` sandbox, with its own OpenCode config and no network access other than the API. The evals need bubblewrap and OpenCode.

### Tasks

Each folder in `src/lmhost/evals/tasks/` holds one task:

| File | Contents |
|---|---|
| `task.toml` | Tier, and the hidden test files of the check |
| `prompt.md` | The request to the model |
| `start/` | The repository the model starts from |
| `solution/` | Files that solve the task when copied over `start/` |
| `hidden/` | Unit tests the model never sees |
| `check.py` | Decides whether the result passes |

Tier 1 holds small single-file tasks. Tiers 2 and 3 hold fixes across modules, shell scripts, configuration edits, debugging from a log or traceback, refactoring and questions about code. Hidden tests are of two kinds: `fail_to_pass` tests fail on the start state and must pass, and `keep_passing` tests pass on the start state and must still pass.

`--verify` runs each check in the sandbox without a model: the start state must fail, its `keep_passing` tests must pass, and the reference solution must pass. A new or changed task needs a passing `--verify`.

## Studies

```sh
PYTHONPATH=src python3 -m lmhost.study <study.toml> [--dry-run]
PYTHONPATH=src python3 -m lmhost.report <study>
PYTHONPATH=src python3 -m lmhost.report --docs
```

A study file names the variants of the settings to compare and how to measure them; the docstring of `src/lmhost/study.py` lists its keys. The study merges each variant into the settings in memory and runs the speed test on it, block by block, while the service is stopped. `--dry-run` prints the runs and their duration. Results go to `benchmarks/results/<study>/`.

`lmhost.report` prints a study's tables in Markdown. In [benchmarks](benchmarks.md), a table between `<!-- report <folder> -->` and `<!-- end report -->` comes from that folder: `--docs` refreshes these tables, and a unit test fails when they differ from the results.

## Benchmark scripts

The scripts in `benchmarks/scripts/` run llama.cpp's `llama-bench` directly, outside the service, and summarize its results. [Benchmarks](benchmarks.md#method) describes each one.
