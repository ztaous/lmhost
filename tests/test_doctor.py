import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lmhost import config, doctor, opencode, paths


class ToolTest(unittest.TestCase):
    def check(self, missing):
        report = doctor.Report()
        with (
            mock.patch.object(doctor.gpu, "device", return_value=None),
            mock.patch.object(doctor.shutil, "which", lambda tool: None if tool in missing else tool),
            mock.patch.object(doctor.subprocess, "run") as run,
            mock.patch.object(doctor.shutil, "disk_usage", return_value=mock.Mock(free=100 << 30)),
            mock.patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            run.return_value.stdout = ""
            doctor.check_system(report)
        return report.problems, out.getvalue()

    def test_missing_bubblewrap_is_a_warning(self):
        base, _ = self.check(set())
        problems, text = self.check({"bwrap"})
        self.assertEqual(problems, base)
        self.assertIn("warn  the evals need missing programs\n      fix: sudo dnf install bubblewrap", text)

    def test_missing_curl_is_a_problem(self):
        base, _ = self.check(set())
        problems, text = self.check({"curl"})
        self.assertEqual(problems, base + 1)
        self.assertIn("FAIL  the service needs missing programs", text)


class OpenCodeCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "opencode"
        self.folder.mkdir()
        patcher = mock.patch.object(paths, "OPENCODE", self.folder)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cfg = config.parse("")

    def check(self):
        report = doctor.Report()
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            doctor.check_opencode(report, self.cfg)
        return report.problems, out.getvalue()

    def write(self, file, models):
        entry = {**opencode.entry(self.cfg), "models": models}
        file.write_text(json.dumps({"providers": {"lmhost": entry}}))

    def test_missing_different_and_matching_entries(self):
        file = self.folder / "opencode.json"
        file.write_text("{}")
        self.assertEqual(
            self.check(),
            (0, f"warn  OpenCode: no providers.lmhost in {file}\n      fix: lmhost opencode install\n"),
        )
        self.write(file, {})
        self.assertIn("differs from the settings", self.check()[1])
        opencode.install(self.cfg)
        self.assertIn("ok    OpenCode entry matches the settings", self.check()[1])

    def test_a_linked_file_is_read_and_the_fix_is_to_copy(self):
        real = self.root / "dotfiles.json"
        real.write_text('{"providers": {"lmhost": {}}}')
        (self.folder / "opencode.json").symlink_to(real)
        problems, text = self.check()
        self.assertEqual(problems, 0)
        self.assertIn(f"fix: add providers.lmhost from lmhost opencode to {self.folder}/opencode.json", text)

    def test_finds_the_entry_in_either_file(self):
        real = self.root / "permissions.json"
        real.write_text("{}")
        (self.folder / "opencode.jsonc").symlink_to(real)
        (self.folder / "opencode.json").write_text("{}")
        opencode.install(self.cfg)
        self.assertIn(f"matches the settings ({self.folder}/opencode.json)", self.check()[1])

    def test_skipped_without_opencode(self):
        with mock.patch.object(doctor.shutil, "which", return_value=None):
            self.assertEqual(self.check(), (0, ""))


if __name__ == "__main__":
    unittest.main()
