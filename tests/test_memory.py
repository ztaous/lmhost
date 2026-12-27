import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lmhost import cli, config, memory
from reference import REFERENCE

PRESSURE = (
    "some avg10=1.25 avg60=0.50 avg300=0.10 total=123\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=0\n"
)


class CgroupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.slice = self.root / "user.slice/user-1000.slice/user@1000.service/lmhost.slice"
        self.slice.mkdir(parents=True)
        (self.slice / "memory.current").write_text(f"{18 << 30}\n")
        (self.slice / "memory.pressure").write_text(PRESSURE)
        patcher = mock.patch.object(memory, "CGROUP", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def systemd(self, group):
        def show(*args, check=True):
            self.assertEqual(args, ("show", "lmhost.slice", "-p", "ControlGroup", "--value"))
            return subprocess.CompletedProcess(args, 0, group + "\n", "")

        return mock.patch.object(memory.service, "systemctl", show)

    def test_slice_state(self):
        with self.systemd("/" + str(self.slice.relative_to(self.root))):
            self.assertEqual(memory.slice_state(), {"current": 18 << 30, "pressure": 1.25})

    def test_an_inactive_slice_has_no_state(self):
        with self.systemd(""):
            self.assertIsNone(memory.slice_state())
        self.assertIsNone(memory.pressure(self.root))


class ResidentTest(unittest.TestCase):
    def test_a_file_just_written_is_in_ram(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "f"
            path.write_bytes(b"x" * 100_000)
            self.assertEqual(memory.resident_bytes(path), 100_000)
            (Path(tmp) / "empty").touch()
            self.assertEqual(memory.resident_bytes(Path(tmp) / "empty"), 0)


class StatusRowsTest(unittest.TestCase):
    def rows(self, state):
        cfg = config.parse(REFERENCE)
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "m"
            model.write_bytes(b"x" * (1 << 20))
            with (
                mock.patch.object(cli.builds, "current", return_value=Path("/b")),
                mock.patch.object(cli.engines, "page_cache_files", return_value=[model, Path(tmp) / "gone"]),
                mock.patch.object(cli.memory, "slice_state", return_value=state),
            ):
                return dict(cli.memory_rows(cfg, config.selected(cfg)))

    def test_rows(self):
        rows = self.rows({"current": 18 << 30, "pressure": 0.5})
        self.assertEqual(rows["model RAM"], "0.0 of 0.0 GiB of model data in RAM")
        self.assertEqual(rows["memory"], "18.0 GiB in use, pressure 0.5 %")
        self.assertEqual(self.rows({"current": 0, "pressure": None})["memory"], "0.0 GiB in use, pressure -")
        self.assertNotIn("memory", self.rows(None))
