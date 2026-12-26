# Development

lmhost is a Python package that uses only the standard library. The commands on this page run from the repository root.

## Source layout

| Path | Contents |
|---|---|
| `src/lmhost/` | The tool: command line (`cli.py`), settings, service units, builds, updates, self-test, OpenCode entry |
| `src/lmhost/bench.py` | Speed test of a running server |
| `src/lmhost/evals/` | Coding tasks for OpenCode, with a sandboxed runner |
| `tests/` | Unit tests |
| `benchmarks/scripts/` | Scripts for `llama-bench` grids and expert-placement sweeps |
| `benchmarks/results/` | Raw results behind [benchmarks](benchmarks.md) |
| `install.sh` | Installs the tool from the checkout |

## Tests and style

```sh
PYTHONPATH=src python3 -m unittest discover -s tests
ruff format --check . && ruff check .
```

The unit tests do not need a GPU, a build or a running service. Ruff uses the settings in `ruff.toml`. After a change to `src/`, `./install.sh` installs it for the service.

## Speed test

```sh
PYTHONPATH=src python3 -m lmhost.bench [--full]
PYTHONPATH=src python3 -m lmhost.bench --summary <results.jsonl>...
```

With no arguments, the speed test measures the service at the address in the settings and compares the result with the previous run; [benchmarks](benchmarks.md#method) lists what it measures. `--full` runs all tests three times. Results go to `~/.local/share/lmhost/results/bench/`.

## Evals

```sh
PYTHONPATH=src python3 -m lmhost.evals [--think] [--repeat N] [--tasks 01,04]
PYTHONPATH=src python3 -m lmhost.evals --verify
```

The evals give small Python coding tasks to `opencode run` through the service and check each result with the task's own check. `--think` uses the model with thinking on, and `--verify` checks the task checks without a model. Results go to `~/.local/share/lmhost/results/eval/`.

Each task runs in a new git repository inside a `bwrap` sandbox, with its own OpenCode config and no network access other than the API. The evals need bubblewrap and OpenCode.

## Benchmark scripts

The scripts in `benchmarks/scripts/` run llama.cpp's `llama-bench` directly, outside the service, and summarize its results. [Benchmarks](benchmarks.md#method) describes each one.
