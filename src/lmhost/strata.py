"""Strata's converted model files: one folder per version of Strata's conversion tools."""

import ast
import hashlib
import shutil
from pathlib import Path

from . import builds, config, paths

TOOLS = ("qwen4_split_gguf.py", "iq_pack.py", "qwen4_neutral_profile.py")
DONE = ".complete"
TRUNK = "trunk40.gguf"
PROFILE = "expert-profile-40x256.bin"
FREE_GIB = 25


def tool_files(tools):
    """The conversion scripts and every module of the tools folder that they import, at any depth."""
    tools = Path(tools)
    found, todo = set(), [tools / name for name in TOOLS]
    while todo:
        path = todo.pop()
        if path in found or not path.is_file():
            continue
        found.add(path)
        for node in ast.walk(ast.parse(path.read_bytes())):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else (
                    [node.module]
                    if isinstance(node, ast.ImportFrom) and node.module and not node.level
                    else []
                )
            )
            todo += [tools / f"{name.split('.')[0]}.py" for name in names]
    return sorted(found)


def conversion_id(tools):
    digest = hashlib.sha256()
    for path in tool_files(tools):
        digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()[:12]


def model_dir(model):
    """The folder of a model's conversions, one subfolder for each conversion id."""
    return paths.MODELS / "strata" / Path(model["file"]).expanduser().stem


def data_dir(model, build_info):
    return model_dir(model) / build_info["conversion"]


def ready(data):
    return (data / DONE).exists()


def convert_command(build):
    return builds.install_command("strata", builds.info(build)["ref"])


def prepare(cfg, build):
    """Convert the Strata preset's model for `build` unless its conversion is complete; None without one."""
    preset = config.model_for(cfg, "strata")
    if preset is None:
        print("no preset uses Strata, so no model is converted")
        return None
    data = data_dir(preset, builds.info(build))
    if ready(data):
        return data
    model = config.model_file(cfg, preset)
    if not model.is_file():
        raise builds.LlmError(f"model file not found: {model}")
    shutil.rmtree(data, ignore_errors=True)
    data.parent.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(data.parent).free >> 30
    if free < FREE_GIB:
        raise builds.LlmError(f"{FREE_GIB} GiB free space needed in {data.parent}, {free} GiB free")
    data.mkdir()
    print(f"converting {model.name} for this Strata build into {paths.short(data)}", flush=True)
    py, tools = build / "terminal/.venv/bin/python", build / "terminal/tools"
    for cmd in (
        [tools / TOOLS[0], "--gguf", model, "--out", data / TRUNK],
        [tools / TOOLS[1], "--gguf", data / TRUNK, "--out", data / "pack", "--compat-bf16"],
        [tools / TOOLS[2], data / PROFILE],
    ):
        builds.run([py, *cmd])
    (data / DONE).touch()
    print(f"prepared {data}")
    return data


def prune(keep):
    """Remove converted model files whose conversion id is not in `keep`; returns the removed folders."""
    removed = [d for d in (paths.MODELS / "strata").glob("*/*") if d.is_dir() and d.name not in keep]
    for data in removed:
        shutil.rmtree(data)
    return removed
