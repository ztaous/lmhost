"""Run a study: measure variants of the settings in alternating order, with the API paused.

Usage (from the repo, with PYTHONPATH=src): python3 -m lmhost.study <study.toml> [--dry-run]

A study file names the variants and how to measure them:

  name = "kv-format"
  preset = "standard"          # quick: gen and pp4096; standard: adds depth, needle, tools and turns
  blocks = 3                   # each block runs every variant once; the order alternates per block
  [[variants]]
  label = "int8"
  settings = { strata = { kv = "int8" } }

Optional per variant: build = "<build folder name>", hold = { gib = 6, kind = "compressible" | "random" },
cpu_load = { threads = 6 }, swappiness = 100, manual = "<step the user does before the variant>". Settings are
merged into the settings file's values in memory; the file and the service stay as they are. An unrecorded run
of the first variant comes first. Each run reads all the model's files into the page cache after its hold
starts, then starts its engine on a spare port, as the self-test does. A swappiness that differs from the
current one asks the user to set it. A hold re-reads 64 MiB of its memory every 10 s and records how long that
takes, as another program returning to idle memory would; a CPU load records its throughput. Results go to
benchmarks/results/<name>/.
"""

import argparse
import copy
import multiprocessing
import random
import statistics
import sys
import tempfile
import threading
import time
import tomllib
from contextlib import ExitStack
from pathlib import Path

from . import bench, builds, config, engines, memory, paths, results, selftest, stats
from .builds import LlmError
from .sysmon import MIB, hold_memory

RESULTS = paths.REPO / "benchmarks" / "results"
PRESETS = {
    "quick": {"tests": "gen,pp4096", "runs": 3, "minutes": 3},
    "standard": {"tests": "gen,pp4096,depth,needle,tools,turns", "runs": 3, "minutes": 15},
}
VARIANT_KEYS = {"label", "settings", "build", "hold", "cpu_load", "swappiness", "manual"}
PROBE_MIB, PROBE_SECONDS = 64, 10


def load(path):
    study = tomllib.loads(Path(path).read_text())
    for key in ("name", "variants"):
        if key not in study:
            raise LlmError(f"{path}: the study needs {key}")
    if study.setdefault("preset", "standard") not in PRESETS:
        raise LlmError(f"{path}: preset must be one of {', '.join(PRESETS)}")
    study.setdefault("blocks", 3)
    labels = [v.get("label") for v in study["variants"]]
    if None in labels or len(set(labels)) != len(labels):
        raise LlmError(f"{path}: each variant needs its own label")
    for variant in study["variants"]:
        unknown = set(variant) - VARIANT_KEYS
        if unknown:
            raise LlmError(f"{path}: variant {variant['label']}: unknown keys {', '.join(sorted(unknown))}")
    return study


def merged(cfg, changes):
    """The settings with `changes` merged in, checked like a settings file."""
    out = copy.deepcopy(cfg)

    def merge(into, update):
        for key, value in update.items():
            if isinstance(value, dict) and isinstance(into.get(key), dict):
                merge(into[key], value)
            else:
                into[key] = value

    merge(out, changes)
    return config.parse(config.render(out))


def order(variants, blocks):
    """(block, variant) pairs; even blocks run the variants in reverse, so no variant always runs first."""
    return [(b, v) for b in range(1, blocks + 1) for v in (variants if b % 2 else variants[::-1])]


def build_of(variant, engine):
    if "build" not in variant:
        return builds.require_current(engine)
    build = builds.engine_dir(engine) / variant["build"]
    if builds.info(build) is None:
        raise LlmError(f"variant {variant['label']}: no finished {engine} build {variant['build']}")
    return build


def burn(counter):
    while True:
        for _ in range(100_000):
            pass
        counter.value += 1


class Conditions(ExitStack):
    """The variant's memory hold, with its re-access probe, and CPU load; rows() gives their results."""

    def __init__(self, variant):
        super().__init__()
        self.variant, self.latencies, self.counters = variant, [], []
        self.stopped = threading.Event()
        self.started = time.monotonic()

    def __enter__(self):
        super().__enter__()
        if hold := self.variant.get("hold"):
            buffer = hold_memory(hold["gib"], compressible=hold.get("kind") == "compressible")
            probe = threading.Thread(target=self.probe, args=(buffer,), daemon=True)
            probe.start()
            self.callback(buffer.clear)
            self.callback(probe.join)
            self.callback(self.stopped.set)
        if load := self.variant.get("cpu_load"):
            for _ in range(load["threads"]):
                counter = multiprocessing.Value("q", 0, lock=False)
                proc = multiprocessing.Process(target=burn, args=(counter,), daemon=True)
                proc.start()
                self.callback(proc.join)
                self.callback(proc.kill)
                self.counters.append(counter)
        self.started = time.monotonic()
        return self

    def probe(self, buffer):
        rng = random.Random(1)
        while not self.stopped.wait(PROBE_SECONDS):
            offset = rng.randrange(0, max(1, len(buffer) - PROBE_MIB * MIB), MIB)
            began = time.monotonic()
            bytes(buffer[offset : offset + PROBE_MIB * MIB])
            self.latencies.append(time.monotonic() - began)

    def rows(self):
        found = []
        if self.latencies:
            ordered = sorted(self.latencies)
            found.append(
                {
                    "test": "probe",
                    "reads": len(ordered),
                    "median_s": statistics.median(ordered),
                    "p95_s": stats.percentile(ordered, 0.95),
                    "max_s": ordered[-1],
                }
            )
        if self.counters:
            seconds = time.monotonic() - self.started
            ops = sum(c.value for c in self.counters) * 100_000 / seconds
            found.append({"test": "cpu_load", "processes": len(self.counters), "mops": ops / 1e6})
        return found


def vmstat(key):
    for line in Path("/proc/vmstat").read_text().splitlines():
        name, _, number = line.partition(" ")
        if name == key:
            return int(number)
    return 0


def plan(study, cfg):
    """The runs in order, with each variant's settings, model and build."""
    runs = []
    for block, variant in order(study["variants"], study["blocks"]):
        settings = merged(cfg, variant.get("settings", {}))
        model = config.selected(settings)
        runs.append((block, variant, settings, model, build_of(variant, model["engine"])))
    return runs


def describe(study, runs):
    preset = PRESETS[study["preset"]]
    lines = [
        f"study {study['name']}: a warm-up run and {len(runs)} runs, {study['preset']} preset"
        f" ({preset['tests']}), about {(len(runs) + 1) * preset['minutes']} min"
    ]
    for block, variant, _, model, build in runs:
        keys = ("hold", "cpu_load", "swappiness", "manual")
        extra = "".join(f", {key} {variant[key]}" for key in keys if key in variant)
        lines.append(f"  block {block}: {variant['label']} ({model['id']} on {build.name}{extra})")
    return "\n".join(lines)


def read_model(settings, model, build):
    for path in engines.page_cache_files(settings, model, build):
        engines.read_through(path)


def bench_argv(url, variant, block, settings, model, build, preset, out_dir, runs=None):
    return [
        variant["label"], "--url", url, "--model", model["name"],
        "--model-file", str(config.model_file(settings, model)),
        "--depth", str(model["context"]),
        "--tests", preset["tests"], "--runs", str(runs or preset["runs"]),
        "--build", str(build), "--variant", variant["label"], "--block", str(block),
        "--out-dir", str(out_dir),
    ]  # fmt: skip


def warm_up(first, preset, log):
    """One unrecorded run of the first variant, so the engine's working set is in RAM before block 1: model
    files read only once are the first pages the kernel takes back when the engine allocates its memory."""
    _, variant, settings, model, build = first
    print(f"warm-up run: {variant['label']}, not recorded", flush=True)
    read_model(settings, model, build)
    with tempfile.TemporaryDirectory() as tmp, selftest.running(settings, model, build, log) as url:
        bench.main(bench_argv(url, variant, 0, settings, model, build, preset, tmp, runs=1), settings)


def run(study, cfg, out_dir=None):
    out_dir = out_dir or RESULTS / study["name"]
    preset = PRESETS[study["preset"]]
    runs = plan(study, cfg)
    print(describe(study, runs), flush=True)
    paths.LOGS.mkdir(parents=True, exist_ok=True)
    log = paths.LOGS / f"study-{study['name']}.log"
    failed = 0
    swappiness = memory.swappiness()
    with selftest.api_paused():
        warm_up(runs[0], preset, log)
        for block, variant, settings, model, build in runs:
            if "manual" in variant:
                input(f"before {variant['label']}: {variant['manual']}\npress Enter when done ")
            while variant.get("swappiness", memory.swappiness()) != memory.swappiness():
                step = f"sudo sysctl vm.swappiness={variant['swappiness']}"
                input(f"before {variant['label']}: {step}\npress Enter when done ")
            kills = vmstat("oom_kill")
            with Conditions(variant) as conditions:
                read_model(settings, model, build)
                with selftest.running(settings, model, build, log) as url:
                    argv = bench_argv(url, variant, block, settings, model, build, preset, out_dir)
                    failed += bool(bench.main(argv, settings))
                    out = builds.latest(out_dir.glob(f"*-{variant['label']}-b{block}.jsonl"))
                    for row in conditions.rows():
                        results.append(out, row | {"variant": variant["label"], "block": block})
                    kills = {"test": "oom_kill", "count": vmstat("oom_kill") - kills}
                    results.append(out, kills | {"variant": variant["label"], "block": block})
    print(f"results: {out_dir}" + (f"; {failed} runs ended with an error" if failed else ""))
    if memory.swappiness() != swappiness:
        print(f"swappiness was {swappiness} before the study: sudo sysctl vm.swappiness={swappiness}")
    return 1 if failed else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m lmhost.study", description=__doc__.splitlines()[0])
    ap.add_argument("file", type=Path, help="study file (TOML)")
    ap.add_argument("--dry-run", action="store_true", help="print the runs without starting them")
    args = ap.parse_args(argv)
    study, cfg = load(args.file), config.load()
    if args.dry_run:
        print(describe(study, plan(study, cfg)))
        return 0
    return run(study, cfg)


if __name__ == "__main__":
    from .cli import guarded

    sys.exit(guarded("study", main))
