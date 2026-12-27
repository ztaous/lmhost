"""lmhost doctor: find problems and print the fix for each."""

import os
import re
import shutil
import socket
import subprocess
from pathlib import Path

from . import builds, config, engines, gguf, gpu, memory, opencode, paths, service, strata, updates
from .builds import LlmError
from .config import ConfigError
from .install import install_info, stale_install

SERVICE_TOOLS = {"curl": "curl"}
EVAL_TOOLS = {"bwrap": "bubblewrap"}
BUILD_TOOLS = {"git": "git-core", "cmake": "cmake", "ninja": "ninja-build", "hipconfig": "hipcc"}
VULKAN_TOOLS = {"glslc": "glslc"}
VULKAN_PACKAGES = ("vulkan-headers", "vulkan-loader-devel", builds.MESA_PACKAGE)
BUILD_PACKAGES = ("rocm-hip-devel", "rocblas-devel", "hipblas-devel")
FREE_GIB = 10
SWAPPINESS = 100
FULL_SLOTS = 2050
SLOTS = re.compile(r"expert cache (\d+) slots")
SYSCTL_CONF = Path("/etc/sysctl.conf")


class Report:
    def __init__(self):
        self.problems = 0

    def ok(self, text):
        print(f"ok    {text}")

    def warn(self, text, fix=None):
        print(f"warn  {text}" + (f"\n      fix: {fix}" if fix else ""))

    def fail(self, text, fix):
        self.problems += 1
        print(f"FAIL  {text}\n      fix: {fix}")


def port_free(host, port):
    try:
        with socket.create_server((host, port)):
            return True
    except OSError:
        return False


def check_service(r, cfg):
    if not service.installed():
        r.fail("the service units are not installed", "run ./install.sh in the repo")
        return
    stale = service.stale_units(cfg)
    if stale:
        r.fail(
            f"the service units do not match the settings: {', '.join(stale)}",
            "run ./install.sh in the repo",
        )
    else:
        r.ok("service units match the settings")
    host, _, port = cfg["service"]["listen"].rpartition(":")
    if service.active(service.SOCKET):
        r.ok(f"the socket listens on {cfg['service']['listen']}")
    elif not port_free(host, int(port)):
        r.fail(
            f"another program uses {cfg['service']['listen']}",
            f"stop it (ss -ltnp 'sport = :{port}' shows it), "
            "or change service.listen with lmhost config edit",
        )
    else:
        r.fail("the socket is not listening", f"systemctl --user enable --now {service.SOCKET}")
    engine_port = config.engine_port(cfg)
    engine_state = service.state(service.ENGINE)
    if engine_state not in ("active", "activating") and not port_free("127.0.0.1", engine_port):
        r.fail(
            f"another program uses the engine port 127.0.0.1:{engine_port}, so the engine cannot start",
            f"stop it (ss -ltnp 'sport = :{engine_port}' shows it), or change service.listen",
        )


def check_gpu_target(r, cfg):
    strata_used = any(config.preset(cfg, i)["engine"] == "strata" for i in cfg["models"])
    if cfg["llama"]["backend"] != "rocm" and not strata_used:
        r.ok("GPU target: not needed, llama.cpp is built with Vulkan")
        return
    version, build_target = gpu.gfx_version(), gpu.target(cfg)
    gpu_name = f"GPU {gpu.gfx_name(version)}" if version else ""
    if build_target:
        override = gpu.override(cfg, build_target)
        detail = f" with HSA_OVERRIDE_GFX_VERSION={override}" if override else ""
        r.ok(f"{gpu_name or 'GPU'}: ROCm builds are made for {build_target}{detail}")
    elif version is None:
        r.fail("the kernel's topology names no GPU target", "set gpu.build_target and gpu.hsa_override")
    elif not gpu.ROCBLAS.is_dir():
        r.fail(
            f"{gpu_name}: rocBLAS is missing, so lmhost cannot choose a build target",
            "sudo dnf install rocblas-devel",
        )
    else:
        r.fail(
            f"{gpu_name}: Fedora's rocBLAS has no kernels for it", "set gpu.build_target and gpu.hsa_override"
        )


def check_build(r, cfg, engine):
    chosen = config.preset(cfg, cfg["model"])
    selected = chosen is not None and engine == chosen["engine"]
    model = config.model_for(cfg, engine)
    if model is None:
        r.ok(f"{engine}: skipped, no preset uses it")
        return
    build = builds.current(engine)
    if build is None:
        (r.fail if selected else r.warn)(f"{engine}: no build", f"lmhost engine install {engine}")
        return
    record = builds.info(build)
    env = {**os.environ, **engines.gpu_env(cfg, build)}
    if engine == "llama":
        probe = [build / "bin/llama-server", "--version"]
    else:
        probe = [build / "terminal/.venv/bin/python", "-c", "import numpy, jinja2"]
    missing = subprocess.run(
        ["ldd", build / ("bin/llama-server" if engine == "llama" else "strata")],
        capture_output=True,
        text=True,
    ).stdout.count("not found")
    runs = subprocess.run(probe, capture_output=True, env=env).returncode == 0
    if missing or not runs:
        r.fail(f"{engine}: build {build.name} does not start", f"lmhost engine update {engine} --rebuild")
    else:
        r.ok(f"{engine}: build {build.name} starts")
    if engine == "llama" and not updates.same_backend(cfg, engine, build):
        r.warn(
            f"llama: build {build.name} uses {builds.backend(record)},"
            f" the settings ask for {cfg['llama']['backend']}",
            "lmhost engine update llama --rebuild",
        )
    made_for, target = record.get("gpu_target"), gpu.target(cfg)
    if builds.backend(record) == "rocm" and made_for and target and made_for != target:
        r.fail(
            f"{engine}: build {build.name} is made for {made_for}, the GPU target is {target}",
            f"lmhost engine update {engine} --rebuild",
        )
    changed = builds.rocm_changes(record)
    if changed:
        r.fail(
            f"{engine}: ROCm changed since this build ({'; '.join(changed)})",
            f"lmhost engine update {engine} --rebuild",
        )
    if engine == "strata":
        data = strata.data_dir(model, record)
        if strata.ready(data):
            r.ok(f"strata: converted model files present ({paths.short(data)})")
        else:
            (r.fail if selected else r.warn)(
                "strata: the model is not converted for this build", strata.convert_command(build)
            )


def check_model(r, cfg):
    if config.preset(cfg, cfg["model"]) is None:
        r.fail("no model preset", "lmhost model add <file>")
        return
    model = config.model_file(cfg)
    fix = f"set models.{cfg['model']}.file with lmhost config edit"
    if not model.is_file():
        r.fail(f"model file not found: {model}", fix)
        return
    try:
        complete = gguf.read(model)["complete"]
    except (gguf.GGUFError, OSError) as e:
        r.fail(f"model file is not usable ({e}): {model}", fix)
        return
    if not complete:
        r.fail(
            f"model file is shorter than its data: {model}",
            "download the file again; an interrupted download leaves a short file",
        )
    else:
        r.ok(f"model file present ({model.stat().st_size / 1e9:.1f} GB)")


def check_opencode(r, cfg):
    present = opencode.files()
    if not present and not shutil.which("opencode"):
        return
    try:
        file = opencode.config_file()
        found = opencode.read(file)
    except LlmError as e:
        r.warn(f"OpenCode: {e}")
        return
    fix = "lmhost opencode install" if opencode.link_target(file) is None else opencode.copy_hint(file)
    if found is None:
        r.warn(f"OpenCode: no {opencode.NAME} in {paths.short(file)}", fix)
    elif found != opencode.entry(cfg):
        r.warn(f"OpenCode: {opencode.NAME} in {paths.short(file)} differs from the settings", fix)
    else:
        r.ok(f"OpenCode entry matches the settings ({paths.short(file)})")


def check_system(r, cfg):
    dev = gpu.device()
    if dev is None or not os.access("/dev/kfd", os.R_OK | os.W_OK):
        r.fail(
            "no usable AMD GPU (sysfs VRAM counters or /dev/kfd missing)",
            "check that the amdgpu driver is loaded and that the user is in the render group",
        )
    else:
        r.ok(f"GPU visible ({gpu.vram_mib(dev)[1]} MiB VRAM)")
    check_gpu_target(r, cfg)
    for folder in (paths.DATA, paths.MODELS):
        target = folder if folder.exists() else paths.HOME
        free = shutil.disk_usage(target).free >> 30
        if free < FREE_GIB:
            r.warn(f"{free} GiB free for {paths.short(folder)}", "free disk space before a build")
    needed = [package for tool, package in SERVICE_TOOLS.items() if not shutil.which(tool)]
    if needed:
        r.fail("the service needs missing programs", f"sudo dnf install {' '.join(needed)}")
    needed = [package for tool, package in EVAL_TOOLS.items() if not shutil.which(tool)]
    if needed:
        r.warn("the evals need missing programs", f"sudo dnf install {' '.join(needed)}")
    missing = [package for tool, package in BUILD_TOOLS.items() if not shutil.which(tool)]
    query = subprocess.run(["rpm", "-q", *BUILD_PACKAGES], capture_output=True, text=True).stdout
    missing += [p for p in BUILD_PACKAGES if f"package {p} is not installed" in query]
    if cfg["llama"]["backend"] == "vulkan":
        missing += [package for tool, package in VULKAN_TOOLS.items() if not shutil.which(tool)]
        query = subprocess.run(["rpm", "-q", *VULKAN_PACKAGES], capture_output=True, text=True).stdout
        missing += [p for p in VULKAN_PACKAGES if f"package {p} is not installed" in query]
    if missing:
        r.warn("build tools missing", f"sudo dnf install {' '.join(missing)}")
    else:
        r.ok("build tools installed")


def check_memory(r, cfg):
    model = config.preset(cfg, cfg["model"])
    if memory.zram_only() and memory.swappiness() != SWAPPINESS:
        fix = [f"printf 'vm.swappiness = {SWAPPINESS}\\n' | sudo tee /etc/sysctl.d/90-lmhost.conf"]
        if SYSCTL_CONF.is_file() and re.search(r"(?m)^\s*vm\.swappiness", SYSCTL_CONF.read_text()):
            fix.append("sudo sed -i '/^\\s*vm.swappiness/d' /etc/sysctl.conf")
        r.warn(
            f"vm.swappiness is {memory.swappiness()}; with swap on zram only, use {SWAPPINESS}",
            "\n           ".join(fix + ["sudo sysctl --system"]),
        )
    log = paths.LOGS / "strata.log"
    if model and model["engine"] == "strata" and cfg["strata"]["kv"] == "int8" and log.is_file():
        slots = SLOTS.findall(log.read_text(errors="replace"))
        if slots and int(slots[-1]) < FULL_SLOTS * 0.8:
            r.warn(
                f"Strata started with {slots[-1]} expert slots, about {FULL_SLOTS} with a free GPU:"
                " other programs held VRAM, which slows generation",
                "close the programs that use VRAM, then lmhost stop and lmhost start",
            )


def run():
    r = Report()
    try:
        cfg = config.load()
        r.ok("settings valid")
    except ConfigError as e:
        r.fail(str(e), "lmhost config edit")
        cfg = config.parse("")
    stale, info = stale_install(), install_info()
    if stale:
        r.fail(stale, "run ./install.sh in the repo")
    elif not (Path(info["repo"]) / "src/lmhost").is_dir():
        r.warn(
            f"the repo at {info['repo']} is not found, so the install was not compared with it",
            "run ./install.sh in the repo's new place",
        )
    else:
        r.ok("installed tool matches its repo checkout")
    check_service(r, cfg)
    for engine in builds.KNOWN_GOOD:
        check_build(r, cfg, engine)
    check_model(r, cfg)
    check_opencode(r, cfg)
    check_memory(r, cfg)
    check_system(r, cfg)
    print(
        f"\n{r.problems} problem{'s' if r.problems != 1 else ''} found"
        if r.problems
        else "\nno problems found"
    )
    return 1 if r.problems else 0
