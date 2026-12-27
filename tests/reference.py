"""The reference setup: settings with a preset for the reference model, and its GPU."""

from unittest import mock

REFERENCE = """[models.qwen4]
file = "~/models/Qwen/Qwen4/Qwen4-35B-A3B-Q4_K_M.gguf"
name = "qwen4-35b-a3b"
engine = "strata"
context = 131072
thinking = true
cpu_moe_layers = 36
"""

# An RX 6600 XT (gfx1032), with Fedora's rocBLAS kernels tuned for gfx1030 only.
GFX1032 = mock.patch.multiple(
    "lmhost.gpu", gfx_version=lambda: 100302, kernel_targets=lambda tuned: {"gfx1030"}
)
