from pathlib import Path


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
