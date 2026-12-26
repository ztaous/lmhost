"""Sweep MoE expert placement (--n-cpu-moe) and ubatch size on one llama.cpp build.

Usage: python3 benchmarks/scripts/moe-sweep.py hip|vulkan <model.gguf> [options] [-- extra llama-bench args]
llama-bench: $LLAMA_BENCH, else the current llama.cpp build of lmhost (HIP); hip|vulkan labels the results.

Each (ubatch, n-cpu-moe) pair runs in its own llama-bench process, so the GPU
memory peaks belong to that pair. disk_read_mib counts every read on the model's
partition while the pair runs, by any program. Per ubatch, the sweep stops at
the first pair that overflows VRAM or fails. A pair counts as overflowed
("spilled") when peak VRAM is within 64 MiB of the total, or when peak GTT
(system memory mapped for the GPU) is more than 256 MiB above the first pair of
that ubatch. GTT growth already present in the first pair is not flagged;
compare peak_gtt_mib with idle_gtt_mib. A pair where llama-bench reports out of
memory writes no rows. --runs repeats each pair to count intermittent failures.
The script exits 1 on other llama-bench failures or when no pair succeeded.
--tests and extra args must not repeat options the script sets (-ngl -fa -r -b
-ub -ncmoe): llama-bench would add test configurations to the same process. Rows are llama-bench JSONL plus:
peak_vram_mib, peak_gtt_mib, idle_gtt_mib, disk_read_mib, spilled, hold_gib, run.
Results: benchmarks/results/<date>-<hhmmss>-<backend>-<model>-moe[-hold<N>].jsonl
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from lmhost import paths  # noqa: E402
from lmhost.sysmon import MIB, Sampler, disk_stat, gpu_sysfs, hold_memory, read_int  # noqa: E402


def settle(gpu, idle_vram, idle_gtt):
    # A crashed process can hold GPU memory for a few seconds after it exits.
    for _ in range(300):
        if (
            read_int(gpu / "mem_info_vram_used") <= idle_vram + 256 * MIB
            and read_int(gpu / "mem_info_gtt_used") <= idle_gtt + 256 * MIB
        ):
            return True
        time.sleep(0.1)
    return False


def run_one(cmd, env, gpu, stat, cwd):
    with Sampler(gpu, stat) as s:
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, cwd=cwd)
    rows = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith("{")]
    return proc, rows, {"vram": s.vram, "gtt": s.gtt}, s.read_mib


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("backend", choices=["hip", "vulkan"])
    ap.add_argument("model", type=Path)
    ap.add_argument("--ubatch", default="512,1024,2048,4096")
    ap.add_argument("--ncmoe", default="40,36,34,32,30,28,26,24,22")
    ap.add_argument("--tests", default="-p 4096 -n 128", help="llama-bench test options")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument(
        "--hold-gib",
        type=int,
        default=0,
        help="hold this much RAM during the sweep to model desktop memory use",
    )
    ap.add_argument("extra", nargs="*", help="after --: extra llama-bench args")
    a = ap.parse_args()

    if a.backend == "vulkan" and not os.environ.get("LLAMA_BENCH"):
        sys.exit("vulkan needs LLAMA_BENCH: lmhost builds only HIP")
    binary = Path(os.environ.get("LLAMA_BENCH") or paths.BUILDS / "llama/current/bin/llama-bench").resolve()
    if not binary.exists():
        sys.exit(f"missing {binary}; run lmhost engine install llama, or set LLAMA_BENCH to llama-bench")
    if not a.model.is_file():
        sys.exit(f"missing model: {a.model}")
    env = dict(os.environ)
    if a.backend == "hip":
        env["HSA_OVERRIDE_GFX_VERSION"] = "10.3.0"

    gpu, stat = gpu_sysfs(), disk_stat(a.model)
    vram_full = read_int(gpu / "mem_info_vram_total") - 64 * MIB
    idle_vram = read_int(gpu / "mem_info_vram_used")
    idle_gtt = read_int(gpu / "mem_info_gtt_used")
    held = hold_memory(a.hold_gib) if a.hold_gib else None

    name = f"{datetime.now():%F-%H%M%S}-{a.backend}-{a.model.stem}-moe"
    name += f"-hold{a.hold_gib}" if held else ""
    out = Path(__file__).resolve().parents[1] / "results" / f"{name}.jsonl"
    log = out.with_suffix(".log")
    failed = False
    for ub in a.ubatch.split(","):
        gtt_base = None
        for n in a.ncmoe.split(","):
            stop = False
            for run in range(1, a.runs + 1):
                cmd = [
                    str(binary),
                    "-m",
                    a.model.name,
                    "-ngl",
                    "99",
                    "-fa",
                    "on",
                    "-r",
                    "3",
                    "-b",
                    str(max(int(ub), 2048)),
                    "-ub",
                    ub,
                    "-ncmoe",
                    n,
                    *a.tests.split(),
                    *a.extra,
                    "-o",
                    "jsonl",
                ]
                tag = f"ub={ub} ncmoe={n} run={run}"
                if not settle(gpu, idle_vram, idle_gtt):
                    print(
                        f"{tag}: GPU memory is still above idle after 30 s; peaks include other programs",
                        flush=True,
                    )
                proc, rows, peaks, read_mib = run_one(cmd, env, gpu, stat, a.model.parent)
                with log.open("a") as f:
                    f.write(f"## {tag} exit={proc.returncode}\n{proc.stderr}\n")
                if proc.returncode or not rows:
                    oom = re.search(r"out of memory|ALLOC_FAILED|OutOfDeviceMemory", proc.stderr)
                    kind = "out of memory" if oom else "failed"
                    print(f"{tag}: llama-bench {kind} (exit {proc.returncode}, see {log})", flush=True)
                    failed = failed or not oom
                    stop = True
                    continue
                gtt_base = peaks["gtt"] if gtt_base is None else gtt_base
                # The amdgpu driver places buffers that do not fit in VRAM in GTT
                # without an error, sometimes before VRAM reads as full.
                spilled = peaks["vram"] >= vram_full or peaks["gtt"] > gtt_base + 256 * MIB
                stop = stop or spilled
                with out.open("a") as f:
                    for r in rows:
                        r.update(
                            peak_vram_mib=peaks["vram"] // MIB,
                            peak_gtt_mib=peaks["gtt"] // MIB,
                            idle_gtt_mib=idle_gtt // MIB,
                            disk_read_mib=round(read_mib),
                            spilled=spilled,
                            hold_gib=a.hold_gib,
                            run=run,
                        )
                        f.write(json.dumps(r) + "\n")
                speeds = "  ".join(f"{'pp' if r['n_prompt'] else 'tg'} {r['avg_ts']:.1f}" for r in rows)
                print(
                    f"{tag}: {speeds}  VRAM {peaks['vram'] // MIB} MiB  GTT {peaks['gtt'] // MIB} MiB"
                    f"  disk {read_mib:.0f} MiB{'  SPILLED' if spilled else ''}",
                    flush=True,
                )
            if stop:
                break
    print(f"saved {out}" if out.exists() else f"no results; see {log}")
    sys.exit(1 if failed or not out.exists() else 0)


if __name__ == "__main__":
    main()
