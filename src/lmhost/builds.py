"""Engine builds: one self-contained folder per build, a `current` link, and build-info.json."""

import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from . import gpu, paths, strata

REPOS = {"llama": "https://github.com/ggml-org/llama.cpp", "strata": "https://github.com/Niko1221/Strata"}
SOURCES = {"llama": "llama.cpp", "strata": "strata"}
KNOWN_GOOD = {"llama": "b13712", "strata": "v0.2.44"}
ROCM_PACKAGES = (
    "rocm-runtime",
    "rocm-hip",
    "rocm-clang",
    "rocm-device-libs",
    "rocm-comgr",
    "rocblas",
    "hipblas",
)
MESA_PACKAGE = "mesa-vulkan-drivers"
INFO = "build-info.json"


class LlmError(Exception):
    pass


def engine_dir(engine):
    return paths.BUILDS / engine


def info(build):
    try:
        return json.loads((Path(build) / INFO).read_text())
    except (OSError, ValueError):
        return None


def linked(engine, name):
    link = engine_dir(engine) / name
    return link.resolve() if link.is_symlink() and info(link) else None


def current(engine):
    return linked(engine, "current")


def previous(engine):
    return linked(engine, "previous")


def set_link(engine, name, build):
    link = engine_dir(engine) / name
    tmp = link.with_name(f".{name}.new")
    tmp.unlink(missing_ok=True)
    tmp.symlink_to(Path(build).name)
    tmp.replace(link)


def require_current(engine):
    build = current(engine)
    if build is None:
        raise LlmError(f"{engine} is not installed: lmhost engine install {engine}")
    return build


def latest(files):
    return max(files, key=lambda p: p.name, default=None)


def switch(engine, build):
    """Make `build` current; the build it replaces becomes the previous build, for lmhost engine rollback."""
    old = current(engine)
    if old and old != Path(build).resolve():
        set_link(engine, "previous", old)
    set_link(engine, "current", build)


def finished(engine):
    """Finished builds, newest first."""
    root = engine_dir(engine)
    if not root.is_dir():
        return []
    found = [p.resolve() for p in root.iterdir() if p.is_dir() and not p.is_symlink() and info(p)]
    return sorted(found, key=lambda p: info(p)["built"], reverse=True)


def prune(engine, keep, also=None):
    """Remove builds beyond `keep`. The current and previous builds and `also` always stay."""
    stay = {current(engine), previous(engine), also and Path(also).resolve()} - {None}
    others = [p for p in finished(engine) if p not in stay]
    removed = others[max(keep - len(stay), 0) :]
    for build in removed:
        shutil.rmtree(build)
    return removed


def rocm_changes(record, versions=None):
    return [
        f"{name} {old} -> {new}"
        for name, new in (versions or rocm_versions()).items()
        if (old := record.get("rocm", {}).get(name)) and old != new
    ]


def package_versions(names):
    out = subprocess.run(
        ["rpm", "-q", "--qf", "%{NAME} %{VERSION}-%{RELEASE}\n", *names],
        capture_output=True,
        text=True,
    ).stdout
    found = dict(line.split(" ", 1) for line in out.splitlines() if line.split(" ", 1)[0] in names)
    return {name: found.get(name, "not installed") for name in names}


def rocm_versions():
    return package_versions(ROCM_PACKAGES)


def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    if subprocess.run([str(c) for c in cmd], **kw).returncode:
        raise LlmError(f"command failed: {cmd[0]} {cmd[1] if len(cmd) > 1 else ''}")


def fetch(engine, ref):
    src = paths.SRC / SOURCES[engine]
    if not (src / ".git").is_dir():
        src.parent.mkdir(parents=True, exist_ok=True)
        run(["git", "clone", "--depth", "1", "--branch", ref, REPOS[engine], src])
    else:
        run(["git", "-C", src, "fetch", "--depth", "1", "origin", "tag", ref])
        run(["git", "-C", src, "-c", "advice.detachedHead=false", "checkout", "--quiet", ref])
    commit = subprocess.run(
        ["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    return src, commit


def hip_toolchain():
    rocm = subprocess.run(["hipconfig", "-R"], capture_output=True, text=True, check=True).stdout.strip()
    llvm = subprocess.run(["hipconfig", "-l"], capture_output=True, text=True, check=True).stdout.strip()
    return Path(rocm), Path(llvm)


def new_build(engine, ref):
    """An empty folder for a build; interrupted builds (no build-info.json) are removed first."""
    root = engine_dir(engine)
    root.mkdir(parents=True, exist_ok=True)
    for p in root.iterdir():
        if p.is_dir() and not p.is_symlink() and not (p / INFO).exists():
            shutil.rmtree(p)
    build = root / f"{ref}-{datetime.now():%Y%m%d-%H%M%S}"
    build.mkdir()
    return build


def finish(engine, build, ref, commit, cfg, backend="rocm", **extra):
    record = {
        "engine": engine,
        "ref": ref,
        "commit": commit,
        "built": datetime.now().isoformat(timespec="seconds"),
        "backend": backend,
        **extra,
    }
    if backend == "rocm":
        record |= {"gpu_target": gpu_target(cfg), "rocm": rocm_versions()}
    else:
        record["mesa"] = package_versions([MESA_PACKAGE])[MESA_PACKAGE]
    write_info(build, record)
    return record


def install_command(engine, ref):
    return f"lmhost engine install {engine} --version {ref}"


def write_info(build, record):
    tmp = Path(build) / f".{INFO}.new"
    tmp.write_text(json.dumps(record, indent=1) + "\n")
    tmp.replace(Path(build) / INFO)


LLAMA_FLAGS = "-DCMAKE_BUILD_TYPE=Release -DLLAMA_BUILD_TESTS=OFF -DCMAKE_BUILD_RPATH_USE_ORIGIN=ON"
STRATA_FLAGS = (
    "-DCMAKE_BUILD_TYPE=Release -DSTRATA_ENABLE_HIP=ON -DSTRATA_ENABLE_CUDA=OFF -DSTRATA_BUILD_TESTS=OFF"
    " -DSTRATA_Q6K_EXPERTS=ON -DSTRATA_GEOMETRY=q4_lite"
)


def cmake(src, tree, flags, targets, env=None):
    run(["cmake", "-S", src, "-B", tree, "-G", "Ninja", *flags], env=env)
    run(["cmake", "--build", tree, "-j", str(os.cpu_count()), "--target", *targets], env=env)


def gpu_target(cfg):
    found = gpu.target(cfg)
    if not found:
        raise LlmError("lmhost cannot tell the GPU target: set gpu.build_target and gpu.hsa_override")
    return found


def backend(record):
    return (record or {}).get("backend", "rocm")


def build_llama(cfg, ref):
    chosen = cfg["llama"]["backend"]
    target = gpu_target(cfg) if chosen == "rocm" else None
    src, commit = fetch("llama", ref)
    tree = paths.SRC / ("llama.cpp-build" if chosen == "rocm" else f"llama.cpp-build-{chosen}")
    if chosen == "vulkan":
        flags, env = [*LLAMA_FLAGS.split(), "-DGGML_VULKAN=ON"], None
    else:
        rocm, llvm = hip_toolchain()
        flags = [*LLAMA_FLAGS.split(), "-DGGML_HIP=ON", f"-DGPU_TARGETS={target}"]
        env = {**os.environ, "HIPCXX": str(llvm / "clang"), "HIP_PATH": str(rocm)}
    cmake(src, tree, flags, ["llama-server", "llama-bench", "llama-cli"], env)
    build = new_build("llama", ref)
    shutil.copytree(tree / "bin", build / "bin", symlinks=True)
    return build, finish("llama", build, ref, commit, cfg, backend=chosen)


def build_strata(cfg, ref):
    target = gpu_target(cfg)
    src, commit = fetch("strata", ref)
    rocm, llvm = hip_toolchain()
    bitcode = next((rocm / "lib64/rocm/llvm/lib/clang").rglob("amdgcn/bitcode"), None)
    if bitcode is None:
        raise LlmError(f"no amdgcn/bitcode folder under {rocm}: install rocm-device-libs")
    flags = [
        *STRATA_FLAGS.split(),
        f"-DCMAKE_HIP_ARCHITECTURES={target}",
        f"-DCMAKE_HIP_COMPILER={llvm}/clang++",
        f"-DCMAKE_HIP_COMPILER_ROCM_ROOT={rocm}",
        f"-DCMAKE_HIP_FLAGS=--rocm-path={rocm} --rocm-device-lib-path={bitcode}",
    ]
    tree = paths.SRC / "strata-build"
    cmake(src / "engine", tree, flags, ["strata"])
    build = new_build("strata", ref)
    shutil.copy2(tree / "strata", build / "strata")
    terminal = build / "terminal"
    shutil.copytree(src / "terminal", terminal, ignore=shutil.ignore_patterns(".venv", "__pycache__"))
    shutil.copytree(src / "engine/third_party/strata-gguf-py", terminal / "third_party/strata-gguf-py")
    run(["/usr/bin/python3", "-m", "venv", terminal / ".venv"])
    run([terminal / ".venv/bin/python", "-m", "pip", "install", "-q", "-r", terminal / "requirements.txt"])
    conversion = strata.conversion_id(terminal / "tools")
    return build, finish("strata", build, ref, commit, cfg, conversion=conversion)


BUILDERS = {"llama": build_llama, "strata": build_strata}
