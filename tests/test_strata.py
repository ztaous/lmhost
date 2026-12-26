import tempfile
import unittest
from pathlib import Path

from lmhost import strata


class ConversionIdTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tools = Path(tmp.name)
        self.write("qwen4_split_gguf.py", "import sys\nfrom _paths import gguf_lib\n")
        self.write("iq_pack.py", "import gguf_reader as G\ndef f():\n    from helper import x\n")
        self.write("qwen4_neutral_profile.py", "import struct\n")
        self.write("_paths.py", "def gguf_lib():\n    import strata_gguf\n")
        self.write("strata_gguf.py", "import numpy\n")
        self.write("gguf_reader.py", "")
        self.write("helper.py", "")
        self.write("unrelated.py", "")

    def write(self, name, text):
        (self.tools / name).write_text(text)

    def test_follows_imports_at_any_depth_and_skips_other_files(self):
        names = {p.name for p in strata.tool_files(self.tools)}
        self.assertEqual(
            names,
            {
                "qwen4_split_gguf.py",
                "iq_pack.py",
                "qwen4_neutral_profile.py",
                "_paths.py",
                "strata_gguf.py",
                "gguf_reader.py",
                "helper.py",
            },
        )

    def test_id_changes_only_with_the_conversion_files(self):
        before = strata.conversion_id(self.tools)
        self.write("unrelated.py", "x = 1\n")
        self.assertEqual(strata.conversion_id(self.tools), before)
        self.write("strata_gguf.py", "import numpy\nx = 1\n")
        self.assertNotEqual(strata.conversion_id(self.tools), before)


if __name__ == "__main__":
    unittest.main()
