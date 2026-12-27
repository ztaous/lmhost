"""Start the selected engine with the settings: `lmhost serve`, run by lmhost-engine.service."""

import json
import os

from . import builds, config, gpu, paths, strata
from .builds import LlmError

STRATA_MODEL_NAME = "qwen4-35b-a3b-q4_k_m"
STRATA_ARCH = "qwen4exp_q4_lite"
# The GGUF architecture, block count, expert count and file type (15: Q4_K_M) of the one model Strata runs.
STRATA_GGUF = ("qwen4exp", 41, 256, 15)
REFERENCE_CONTEXT = 131072
REFERENCE_CPU_MOE_LAYERS = 36


def drop_cache(path):
    if path.is_file():
        fd = os.open(path, os.O_RDONLY)
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        finally:
            os.close(fd)


def read_through(path):
    buf = bytearray(16 << 20)
    with open(path, "rb", buffering=0) as f:
        while f.readinto(buf):
            pass


def strata_data(cfg):
    build, model = builds.current("strata"), config.model_for(cfg, "strata")
    return strata.data_dir(model, builds.info(build)) if build and model else None


def options(table):
    return [str(x) for option, value in table.items() for x in (option, value)]


def llama_argv(cfg, model, build, port):
    llama = cfg["llama"]
    table = {
        "-m": config.model_file(cfg, model),
        "--alias": model["name"],
        "--host": "127.0.0.1",
        "--port": port,
        "-ub": llama["ubatch"],
        "-b": llama["ubatch"],
        "-fa": "on",
        "-c": model["context"],
        "-np": 1,
        "--cache-ram": llama["cache_ram_mib"],
    }
    if llama["threads"] != "auto":
        table["-t"] = llama["threads"]
    if model["cpu_moe_layers"] != "auto":
        table |= {"-ngl": 99, "--n-cpu-moe": model["cpu_moe_layers"]}
    return [str(build / "bin/llama-server"), *options(table), "--jinja", *llama["extra_args"]]


def strata_config(cfg, model, build, data, port, log=None):
    trunk = data / strata.TRUNK
    table = {
        "--pack": data / "pack",
        "--native": trunk,
        "--native-dense-gguf": trunk,
        "--ple-gguf": config.model_file(cfg, model),
        "--expert-profile": data / strata.PROFILE,
        "--expert-cache": "auto",
        "--prefill": 4096,
        "--vram-reserve-mib": 512,
        "--kv": cfg["strata"]["kv"],
        "--spec": 2,
        "--max-context": model["context"],
    }
    args = [*options(table), "--mmap-experts", "--conversation-cache-mib", str(cfg["strata"]["cache_mib"])]
    return {
        "exe": str(build / "strata"),
        "args": args + cfg["strata"]["extra_args"],
        "cwd": str(build / "terminal"),
        "backend": "hip",
        "tokenizer": str(data / "pack/tokenizer"),
        "model_name": STRATA_MODEL_NAME,
        "aliases": [model["name"]],
        "arch": STRATA_ARCH,
        "log": str(log or paths.LOGS / "strata.log"),
        "port": port,
        "env": gpu_env(cfg, build),
    }


def gpu_env(cfg, build):
    """The ROCm environment for a build: the HSA override for the target it was built for, which Vulkan
    builds do not use."""
    record = builds.info(build) or {}
    if builds.backend(record) != "rocm":
        return {}
    override = gpu.override(cfg, record.get("gpu_target") or gpu.target(cfg))
    return {"HSA_OVERRIDE_GFX_VERSION": override} if override else {}


def launch(cfg, model, build, port, name="strata"):
    """The command line and folder that start `model` on `build` of its engine on `port`; reads its model
    data first."""
    file = config.model_file(cfg, model)
    if not file.is_file():
        raise LlmError(f"model file not found: {file}")
    # Both engines read model data through the page cache, and it cannot hold both engines' files:
    # drop the other engine's file, then read this engine's file once so the first request is fast.
    if model["engine"] == "llama":
        other = strata_data(cfg)
        if other:
            drop_cache(other / strata.TRUNK)
        read_through(file)
        return llama_argv(cfg, model, build, port), None
    data = strata.data_dir(model, builds.info(build))
    if not strata.ready(data):
        raise LlmError(f"the model is not converted for this build: run {strata.convert_command(build)}")
    paths.LOGS.mkdir(parents=True, exist_ok=True)
    conf = paths.runtime() / f"{name}.json"
    conf.parent.mkdir(parents=True, exist_ok=True)
    log = paths.LOGS / f"{name}.log"
    conf.write_text(json.dumps(strata_config(cfg, model, build, data, port, log), indent=1))
    drop_cache(file)
    read_through(data / strata.TRUNK)
    python = str(build / "terminal/.venv/bin/python")
    argv = [python, "-m", "serve.server", "--engine", "strata", "--config", str(conf), "--port", str(port)]
    return argv, build / "terminal"


def page_cache_files(cfg, model, build):
    """The files the engine reads through the page cache while it runs."""
    if model["engine"] == "llama":
        return [config.model_file(cfg, model)]
    data = strata.data_dir(model, builds.info(build))
    return [data / strata.TRUNK, *(p for p in (data / "pack").rglob("*") if p.is_file())]


def serve(cfg):
    model = config.selected(cfg)
    build = builds.require_current(model["engine"])
    argv, cwd = launch(cfg, model, build, config.engine_port(cfg))
    if cwd:
        os.chdir(cwd)
    os.execve(argv[0], argv, {**os.environ, **gpu_env(cfg, build)})
