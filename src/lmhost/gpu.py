import re
from pathlib import Path

TOPOLOGY = Path("/sys/class/kfd/kfd/topology/nodes")
ROCBLAS = Path("/usr/lib64/rocblas/library")


def device():
    """The sysfs folder of the first amdgpu device with VRAM counters, or None."""
    for card in sorted(Path("/sys/class/drm").glob("card[0-9]*")):
        dev = card / "device"
        if (dev / "mem_info_vram_used").exists():
            return dev
    return None


def vram_mib(dev):
    used, total = ((dev / f"mem_info_vram_{k}").read_text() for k in ("used", "total"))
    return int(used) >> 20, int(total) >> 20


def gfx_version():
    """The gfx_target_version of the first GPU in the kernel's topology, such as 100302, or None."""
    nodes = [p for p in TOPOLOGY.glob("*/properties") if p.parent.name.isdigit()]
    for properties in sorted(nodes, key=lambda p: int(p.parent.name)):
        for line in properties.read_text().splitlines():
            key, _, value = line.partition(" ")
            if key == "gfx_target_version" and value.strip().isdigit() and int(value):
                return int(value)
    return None


def gfx_name(version):
    major, minor, step = version // 10000, version // 100 % 100, version % 100
    return f"gfx{major}{minor:x}{step:x}"


def kernel_targets(tuned):
    """The GPU targets that Fedora's rocBLAS has kernels for; with `tuned`, only those with tuned kernels
    rather than the generic fallback kernels."""
    files = (p.name for p in ROCBLAS.glob("*"))
    if tuned:
        files = (name for name in files if name.endswith(".co") and "fallback" not in name)
    return {target for name in files for target in re.findall(r"gfx[0-9a-f]+", name)}


def override_for(build_target):
    """The HSA_OVERRIDE_GFX_VERSION that runs code built for `build_target` on this GPU: "" when it is
    the GPU's own target."""
    version = gfx_version()
    if version is None or build_target == gfx_name(version):
        return ""
    digits = build_target.removeprefix("gfx")
    return f"{digits[:-2]}.{int(digits[-2], 16)}.{int(digits[-1], 16)}"


def detect():
    """The target the engines are built for: the GPU's own target if rocBLAS has tuned kernels for it,
    else its family's first target if that one has them, else its own target if rocBLAS has any kernels
    for it. None when the GPU or its kernels are missing."""
    version = gfx_version()
    if version is None:
        return None
    own, base = gfx_name(version), gfx_name(version - version % 100)
    tuned = kernel_targets(tuned=True)
    for found in (own, base):
        if found in tuned:
            return found
    return own if own in kernel_targets(tuned=False) else None


def target(cfg):
    """The GPU target for new ROCm builds; "auto" takes the detected target, which is None when the GPU
    is unknown."""
    build_target = cfg["gpu"]["build_target"]
    return detect() if build_target == "auto" else build_target


def override(cfg, build_target):
    """The HSA_OVERRIDE_GFX_VERSION for a build made for `build_target` ("" for none); "auto" derives it
    from the build's target and the GPU's own."""
    setting = cfg["gpu"]["hsa_override"]
    return override_for(build_target) if setting == "auto" else setting
