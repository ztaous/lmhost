import struct
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from lmhost import doctor, gguf


def string(text):
    data = text.encode()
    return struct.pack("<Q", len(data)) + data


def model_file(meta, tensors, data_bytes):
    """A GGUF v3 file: `meta` maps keys to strings or u32 values; `tensors` are (dims, type, offset)."""
    out = b"GGUF" + struct.pack("<IQQ", 3, len(tensors), len(meta) + 2)
    out += string("tokenizer.ggml.tokens") + struct.pack("<IIQ", 9, 8, 2) + string("a") + string("b")
    out += string("tokenizer.ggml.scores") + struct.pack("<IIQ2f", 9, 6, 2, 0.5, 0.25)
    for key, value in meta.items():
        out += string(key)
        out += (
            struct.pack("<I", 8) + string(value) if isinstance(value, str) else struct.pack("<II", 4, value)
        )
    for n, (dims, kind, offset) in enumerate(tensors):
        out += string(f"t{n}") + struct.pack("<I", len(dims)) + struct.pack(f"<{len(dims)}Q", *dims)
        out += struct.pack("<IQ", kind, offset)
    out += b"\0" * (-len(out) % 32)
    return out + b"\1" * data_bytes


META = {
    "general.architecture": "llama",
    "llama.context_length": 8192,
    "tokenizer.chat_template": "{% if enable_thinking %}...{% endif %}",
}
TENSORS = [([64], 0, 0), ([256], 12, 256)]


class ReadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "m.gguf"

    def test_metadata_and_a_complete_file(self):
        self.path.write_bytes(model_file(META, TENSORS, 400))
        meta = gguf.read(self.path)
        self.assertEqual((gguf.context_length(meta), gguf.has_thinking(meta)), (8192, True))
        self.assertNotIn("tokenizer.ggml.tokens", meta)
        self.assertTrue(meta["complete"])

    def test_a_short_file_is_not_complete(self):
        self.path.write_bytes(model_file(META, TENSORS, 399))
        self.assertFalse(gguf.read(self.path)["complete"])

    def test_not_gguf_or_cut_in_the_header(self):
        self.path.write_bytes(b"GGML" + b"\0" * 64)
        with self.assertRaises(gguf.GGUFError):
            gguf.read(self.path)
        self.path.write_bytes(model_file(META, TENSORS, 400)[:40])
        with self.assertRaises(gguf.GGUFError):
            gguf.read(self.path)

    def test_damaged_headers_are_errors(self):
        good = model_file(META, TENSORS, 400)
        huge_key = good[:24] + struct.pack("<Q", 1 << 40) + good[32:]
        zero_align = model_file({**META, "general.alignment": 0}, TENSORS, 400)
        for data in (huge_key, zero_align):
            self.path.write_bytes(data)
            with self.assertRaises(gguf.GGUFError):
                gguf.read(self.path)

    def test_doctor_reports_a_short_file(self):
        self.path.write_bytes(model_file(META, TENSORS, 100))
        report = doctor.Report()
        with (
            unittest.mock.patch.object(doctor.config, "model_file", return_value=self.path),
            unittest.mock.patch("sys.stdout"),
        ):
            doctor.check_model(report, {"model": "a", "models": {"a": {"file": "m"}}})
        self.assertEqual(report.problems, 1)


if __name__ == "__main__":
    unittest.main()
