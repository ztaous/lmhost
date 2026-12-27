"""How much of the model is in RAM, and the memory use and pressure of lmhost.slice."""

import ctypes
import mmap
import os
from pathlib import Path

from . import service

CGROUP = Path("/sys/fs/cgroup")
PROC = Path("/proc")
BLOCK = Path("/sys/block")
GIB = 1 << 30


def resident_bytes(path):
    """Bytes of the file in the page cache, from mincore(2) on a read-only mapping."""
    size = Path(path).stat().st_size
    if not size:
        return 0
    libc = ctypes.CDLL(None, use_errno=True)
    libc.mmap.restype = ctypes.c_void_p
    libc.mmap.argtypes = [
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_long,
    ]
    libc.mincore.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p]
    libc.munmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    with open(path, "rb") as f:
        addr = libc.mmap(None, size, mmap.PROT_READ, mmap.MAP_SHARED, f.fileno(), 0)
    if addr is None or addr == ctypes.c_void_p(-1).value:
        raise OSError(ctypes.get_errno(), f"mmap failed: {path}")
    try:
        page = os.sysconf("SC_PAGE_SIZE")
        pages = ctypes.create_string_buffer((size + page - 1) // page)
        if libc.mincore(addr, size, pages):
            raise OSError(ctypes.get_errno(), f"mincore failed: {path}")
        return min(size, (len(pages.raw) - pages.raw.count(0)) * page)
    finally:
        libc.munmap(addr, size)


def slice_cgroup():
    """The cgroup folder of lmhost.slice, or None while it is not active."""
    group = service.systemctl("show", service.SLICE, "-p", "ControlGroup", "--value", check=False)
    group = group.stdout.strip()
    return CGROUP / group.lstrip("/") if group else None


def value(folder, name):
    try:
        return (folder / name).read_text().strip()
    except OSError:
        return None


def pressure(folder):
    """The share of the last 10 seconds in which some of the cgroup's tasks waited for memory, in %."""
    for line in (value(folder, "memory.pressure") or "").splitlines():
        if line.startswith("some "):
            return float(dict(f.split("=") for f in line.split()[1:])["avg10"])
    return None


def slice_state():
    """None while lmhost.slice is not active, else its memory use in bytes and its memory pressure."""
    folder = slice_cgroup()
    if folder is None or not folder.is_dir():
        return None
    return {"current": int(value(folder, "memory.current") or 0), "pressure": pressure(folder)}


def zram_only():
    """True when all swap is on zram devices without a backing device, which keep the pages in RAM."""
    devices = [
        Path(line.split()[0]).name for line in (value(PROC, "swaps") or "").splitlines()[1:] if line.strip()
    ]
    return bool(devices) and all(
        d.startswith("zram") and value(BLOCK / d, "backing_dev") in (None, "none") for d in devices
    )


def swappiness():
    return int(value(PROC / "sys/vm", "swappiness") or 60)


def gib(n):
    return f"{n / GIB:.1f} GiB"
