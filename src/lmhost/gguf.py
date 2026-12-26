"""Read the settings and tensor table of a GGUF model file."""

import struct
from pathlib import Path

# ggml tensor types: (values per block, bytes per block). From ggml's type traits.
TYPE_SIZES = {
    0: (1, 4),
    1: (1, 2),
    2: (32, 18),
    3: (32, 20),
    6: (32, 22),
    7: (32, 24),
    8: (32, 34),
    9: (32, 36),
    10: (256, 84),
    11: (256, 110),
    12: (256, 144),
    13: (256, 176),
    14: (256, 210),
    15: (256, 292),
    16: (256, 66),
    17: (256, 74),
    18: (256, 98),
    19: (256, 50),
    20: (32, 18),
    21: (256, 110),
    22: (256, 82),
    23: (256, 136),
    24: (1, 1),
    25: (1, 2),
    26: (1, 4),
    27: (1, 8),
    28: (1, 8),
    29: (256, 56),
    30: (1, 2),
    34: (256, 54),
    35: (256, 66),
    39: (32, 17),
}
SCALARS = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}
STRING, ARRAY = 8, 9


class GGUFError(Exception):
    pass


class Reader:
    def __init__(self, f, size):
        self.f, self.size = f, size

    def unpack(self, fmt):
        size = struct.calcsize("<" + fmt)
        data = self.f.read(size)
        if len(data) != size:
            raise GGUFError("the file ends inside its header")
        return struct.unpack("<" + fmt, data)[0]

    def length(self, count, item_size=1):
        if count * item_size > self.size - self.f.tell():
            raise GGUFError("a length in the header is larger than the file")
        return count

    def string(self):
        return self.f.read(self.length(self.unpack("Q"))).decode("utf-8", "replace")

    def value(self, kind, keep=True):
        if kind == STRING:
            return self.string()
        if kind == ARRAY:
            item, count = self.unpack("I"), self.unpack("Q")
            if not keep and item in SCALARS:
                size = struct.calcsize("<" + SCALARS[item])
                self.f.seek(self.length(count, size) * size, 1)
                return None
            if item == ARRAY:
                raise GGUFError("arrays of arrays are not supported")
            self.length(count, 8 if item == STRING else 1)
            values = [self.value(item, keep) for _ in range(count)]
            return values if keep else None
        if kind not in SCALARS:
            raise GGUFError(f"unknown value type {kind}")
        return self.unpack(SCALARS[kind])


def read(path):
    """The metadata (arrays left out) and `complete`: False when the file is shorter than its tensor data."""
    with open(path, "rb") as f:
        if f.read(4) != b"GGUF":
            raise GGUFError("not a GGUF file")
        r = Reader(f, Path(path).stat().st_size)
        if r.unpack("I") < 2:
            raise GGUFError("GGUF version 1 is not supported")
        tensors, entries = r.length(r.unpack("Q"), 8), r.length(r.unpack("Q"), 8)
        meta = {}
        for _ in range(entries):
            key, kind = r.string(), r.unpack("I")
            value = r.value(kind, keep=kind != ARRAY)
            if kind != ARRAY:
                meta[key] = value
        end = 0
        for _ in range(tensors):
            r.string()
            dims = [r.unpack("Q") for _ in range(r.length(r.unpack("I"), 8))]
            kind, offset = r.unpack("I"), r.unpack("Q")
            count = 1
            for d in dims:
                count *= d
            block, size = TYPE_SIZES.get(kind, (count or 1, 1))
            end = max(end, offset + count // block * size)
        align = meta.get("general.alignment", 32)
        if not isinstance(align, int) or isinstance(align, bool) or align < 1:
            raise GGUFError("general.alignment is not a positive integer")
        start = -(-f.tell() // align) * align
        f.seek(0, 2)
        meta["complete"] = f.tell() >= start + end
    return meta


def context_length(meta):
    value = meta.get(f"{meta.get('general.architecture')}.context_length")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def has_thinking(meta):
    """True when the chat template has Qwen's enable_thinking switch."""
    template = meta.get("tokenizer.chat_template")
    return isinstance(template, str) and "enable_thinking" in template
