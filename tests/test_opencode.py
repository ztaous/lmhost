import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lmhost import config, opencode, paths
from lmhost.builds import LlmError
from reference import REFERENCE


class ProviderTest(unittest.TestCase):
    def test_entry_follows_the_settings(self):
        cfg = config.parse(
            '[service]\nlisten = "127.0.0.1:9000"\n'
            '[models.a]\nfile = "a"\nengine = "llama"\nname = "m"\ncontext = 16384\n'
            "thinking = true\n"
        )
        entry = opencode.provider(cfg)["providers"]["lmhost"]
        self.assertEqual(entry["settings"]["baseURL"], "http://127.0.0.1:9000/v1")
        self.assertEqual(set(entry["models"]), {"m", "m-nothink"})
        self.assertEqual(entry["models"]["m"]["modelID"], "m")
        self.assertEqual(entry["models"]["m"]["limit"], {"context": 16384, "output": 8192})
        self.assertEqual(entry["models"]["m-nothink"]["limit"], {"context": 16384, "output": 4096})
        self.assertTrue(entry["models"]["m"]["capabilities"]["tools"])
        self.assertNotIn("body", entry["models"]["m"])
        body = entry["models"]["m-nothink"]["body"]
        self.assertEqual(body, {"chat_template_kwargs": {"enable_thinking": False}})

    def test_the_reference_preset_lists_both_thinking_modes(self):
        found = opencode.provider(config.parse(REFERENCE))["providers"]["lmhost"]["models"]
        self.assertEqual(set(found), {"qwen4-35b-a3b", "qwen4-35b-a3b-nothink"})
        self.assertEqual(found["qwen4-35b-a3b"]["limit"]["context"], 131072)

    def test_every_preset_is_listed_and_thinking_off_only_where_supported(self):
        cfg = config.parse(
            '[models.big]\nfile = "~/m/big.gguf"\nthinking = true\nengine = "strata"\ncontext = 131072\n'
            '[models.small]\nfile = "~/m/small.gguf"\nengine = "llama"\ncontext = 8192\n'
        )
        found = opencode.provider(cfg)["providers"]["lmhost"]["models"]
        self.assertEqual(set(found), {"big", "big-nothink", "small"})
        self.assertEqual(found["big"]["limit"], {"context": 131072, "output": 8192})
        self.assertEqual(found["small"]["limit"], {"context": 8192, "output": 4096})
        self.assertNotIn("body", found["small"])


class ConfigFileTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "opencode"
        patcher = mock.patch.object(paths, "OPENCODE", self.folder)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cfg = config.parse(REFERENCE)

    def test_creates_opencode_json_when_there_is_no_file(self):
        self.assertTrue(opencode.install(self.cfg))
        data = json.loads((self.folder / "opencode.json").read_text())
        self.assertEqual(data["providers"]["lmhost"], opencode.entry(self.cfg))
        self.assertFalse(opencode.install(self.cfg))
        self.assertEqual(opencode.managed(), self.folder / "opencode.json")

    def test_writes_the_regular_file_next_to_a_linked_one(self):
        self.folder.mkdir()
        real = self.root / "permissions.json"
        real.write_text('{"permission": {}}')
        (self.folder / "opencode.jsonc").symlink_to(real)
        (self.folder / "opencode.json").write_text('{"theme": "x"}')
        self.assertEqual(opencode.config_file(), self.folder / "opencode.json")
        opencode.install(self.cfg)
        self.assertEqual(real.read_text(), '{"permission": {}}')
        self.assertEqual(opencode.managed(), self.folder / "opencode.json")

    def test_two_regular_files_need_a_choice_unless_one_has_the_entry(self):
        self.folder.mkdir()
        (self.folder / "opencode.jsonc").write_text("{}")
        (self.folder / "opencode.json").write_text("{}")
        with self.assertRaises(LlmError):
            opencode.managed()
        (self.folder / "opencode.json").write_text('{"providers": {"lmhost": {}}}')
        self.assertEqual(opencode.config_file(), self.folder / "opencode.json")

    def test_keeps_the_file_mode_and_leaves_a_broken_file_alone(self):
        self.folder.mkdir()
        file = self.folder / "opencode.json"
        file.write_text('{"theme": "x"}')
        file.chmod(0o600)
        opencode.install(self.cfg)
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        file.write_text('{"theme": }')
        with self.assertRaises(LlmError):
            opencode.install(self.cfg)
        self.assertEqual(file.read_text(), '{"theme": }')
        self.assertEqual([p.name for p in self.folder.iterdir()], ["opencode.json"])

    def test_a_linked_folder_is_never_written(self):
        real = self.root / "dotfiles"
        real.mkdir()
        (real / "opencode.json").write_text("{}")
        self.folder.symlink_to(real)
        with self.assertRaises(LlmError) as e:
            opencode.install(self.cfg)
        self.assertIn("is a link to", str(e.exception))
        self.assertEqual((real / "opencode.json").read_text(), "{}")
        self.assertIsNone(opencode.managed())

    def test_an_entry_in_a_linked_file_is_not_copied(self):
        self.folder.mkdir()
        real = self.root / "permissions.json"
        real.write_text('{"providers": {"lmhost": {}}}')
        (self.folder / "opencode.jsonc").symlink_to(real)
        (self.folder / "opencode.json").write_text("{}")
        self.assertEqual(opencode.config_file(), self.folder / "opencode.jsonc")
        with self.assertRaises(LlmError) as e:
            opencode.remove()
        self.assertIn("so lmhost does not change it", str(e.exception))
        self.assertEqual((self.folder / "opencode.json").read_text(), "{}")

    def test_an_empty_file_is_filled_and_windows_line_ends_stay(self):
        self.folder.mkdir()
        file = self.folder / "opencode.json"
        file.write_text("")
        self.assertIsNone(opencode.read(file))
        self.assertFalse(opencode.remove())
        opencode.install(self.cfg)
        self.assertEqual(opencode.read(file), opencode.entry(self.cfg))
        file.write_bytes(b'{\r\n  "theme": "x"\r\n}\r\n')
        opencode.install(self.cfg)
        opencode.remove()
        self.assertEqual(file.read_bytes(), b'{\r\n  "theme": "x"\r\n}\r\n')

    def test_remove_drops_an_emptied_providers_table_only(self):
        self.folder.mkdir()
        file = self.folder / "opencode.json"
        file.write_text('{\n  "providers": {\n    "other": {}\n  }\n}\n')
        opencode.install(self.cfg)
        self.assertTrue(opencode.remove())
        self.assertEqual(file.read_text(), '{\n  "providers": {\n    "other": {}\n  }\n}\n')
        file.write_text('{\n  "theme": "x"\n}\n')
        opencode.install(self.cfg)
        opencode.remove()
        self.assertEqual(file.read_text(), '{\n  "theme": "x"\n}\n')
        self.assertFalse(opencode.remove())
        file.write_text('{\n  "providers": {}\n}\n')
        self.assertFalse(opencode.remove())


if __name__ == "__main__":
    unittest.main()
