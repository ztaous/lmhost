"""GPU memory, RAM and disk-read sampling shared by the benchmark runners."""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import gpu

MIB = 1 << 20


def gpu_sysfs():
    dev = gpu.device()
    if dev is None:
        sys.exit("no amdgpu device with mem_info_vram_used")
    return dev


def disk_stat(model):
    src = subprocess.run(
        ["findmnt", "-no", "SOURCE", "-T", str(model)], capture_output=True, text=True, check=True
    ).stdout.strip()
    return Path("/sys/class/block") / Path(src.split("[")[0]).name / "stat"


def read_int(path):
    return int(path.read_text().split()[0])


def sectors_read(stat):
    return int(stat.read_text().split()[2])


def hold_memory(gib, compressible=False):
    """Fill `gib` GiB of RAM: random pages, which zram cannot compress, or text pages, which it can."""
    block = text_block() if compressible else os.urandom(MIB)
    buf = bytearray(gib * 1024 * MIB)
    for off in range(0, len(buf), MIB):
        buf[off : off + MIB] = block
    return buf


def text_block():
    source = Path(os.__file__).read_bytes()
    return (source * (MIB // len(source) + 1))[:MIB]


def mem_available():
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024
    return 0


class Sampler:
    """Peak VRAM and GTT, lowest MemAvailable and disk reads while the block runs."""

    def __init__(self, gpu, stat):
        self.gpu, self.stat = gpu, stat

    def __enter__(self):
        self.vram = self.gtt = 0
        self.min_avail = mem_available()
        self._done = threading.Event()
        self._start = sectors_read(self.stat)
        self._thread = threading.Thread(target=self._sample)
        self._thread.start()
        return self

    def _sample(self):
        while not self._done.is_set():
            self.vram = max(self.vram, read_int(self.gpu / "mem_info_vram_used"))
            self.gtt = max(self.gtt, read_int(self.gpu / "mem_info_gtt_used"))
            self.min_avail = min(self.min_avail, mem_available())
            time.sleep(0.1)

    def __exit__(self, *exc):
        self._done.set()
        self._thread.join()
        self.read_mib = (sectors_read(self.stat) - self._start) * 512 / MIB
