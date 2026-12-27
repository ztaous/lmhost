"""Result files (JSONL). Version 2 starts with a manifest row of the run conditions, and every other row
has "type": "row". Files without a manifest are version 1 and are read the same way."""

import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from . import builds, gpu, install, memory, paths

SCHEMA = 2
REPO = paths.REPO


def command(*argv):
    try:
        out = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def lmhost_commit():
    """The commit of the running code: the repo checkout's (with -dirty), else the installed copy's."""
    if (REPO / ".git").exists():
        found = command("git", "-C", str(REPO), "describe", "--always", "--dirty", "--abbrev=10")
        if found:
            return found
    info = install.install_info()
    return info["commit"] if info else None


def settings_hash(cfg):
    return hashlib.sha256(json.dumps(cfg, sort_keys=True, default=str).encode()).hexdigest()[:16]


def meminfo_gib():
    fields = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        name, value = line.split(":", 1)
        if name in ("MemFree", "MemAvailable", "Cached"):
            fields[name] = round(int(value.split()[0]) / 2**20, 2)
    return fields


def gpu_state():
    dev = gpu.device()
    if dev is None:
        return {}
    state = {}
    clocks = (dev / "pp_dpm_sclk").read_text().splitlines() if (dev / "pp_dpm_sclk").exists() else []
    state["gpu_sclk"] = next(
        (line.split(":", 1)[1].strip(" *") for line in clocks if line.endswith("*")), None
    )
    temps = sorted(dev.glob("hwmon/hwmon*/temp1_input"))
    state["gpu_temp_c"] = int(temps[0].read_text()) / 1000 if temps else None
    return state


def opencode_version():
    found = shutil.which("opencode")
    if not found:
        return None
    package = Path(found).resolve().parents[1] / "package.json"
    try:
        return json.loads(package.read_text())["version"]
    except (OSError, ValueError, KeyError):
        return None


def build_fields(build):
    if build is None:
        return {}
    record = builds.info(build) or {}
    return {"build": build.name, "build_commit": record.get("commit"), "backend": builds.backend(record)}


def manifest(cfg=None, build=None, model_file=None, **extra):
    """The run conditions: code, settings, engine build, model file, system versions and load."""
    model_file = Path(model_file) if model_file else None
    return {
        "type": "manifest",
        "schema": SCHEMA,
        "time": datetime.now().isoformat(timespec="seconds"),
        "lmhost": lmhost_commit(),
        "settings": settings_hash(cfg) if cfg is not None else None,
        **build_fields(build),
        "model_file": model_file.name if model_file else None,
        "model_bytes": model_file.stat().st_size if model_file and model_file.exists() else None,
        "kernel": os.uname().release,
        "rocm": builds.rocm_versions().get("rocm-runtime"),
        "mesa": builds.package_versions([builds.MESA_PACKAGE]).get(builds.MESA_PACKAGE),
        "opencode": opencode_version(),
        **gpu_state(),
        **{f"{k.lower()}_gib": v for k, v in meminfo_gib().items()},
        "load": [round(x, 2) for x in os.getloadavg()],
        "swappiness": memory.swappiness(),
        **extra,
    }


def start(path, fields):
    """Create a result file with its manifest row."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(fields) + "\n")


def append(path, row):
    with path.open("a") as f:
        f.write(json.dumps({"type": "row", **row}) + "\n")


def read(path):
    """(manifest or None, rows) of a version 1 or 2 result file."""
    head, rows = None, []
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        if item.get("type") == "manifest":
            head = item
        else:
            item.pop("type", None)
            rows.append(item)
    return head, rows


def rows(path):
    return read(path)[1]
