import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lmhost import config, results


class FileTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "sub" / "run.jsonl"

    def tearDown(self):
        self.dir.cleanup()

    def test_a_version_2_file_has_a_manifest_then_typed_rows(self):
        results.start(self.path, {"type": "manifest", "schema": 2, "lmhost": "abc"})
        results.append(self.path, {"test": "gen", "tg_ts": 30.5})
        lines = [json.loads(line) for line in self.path.read_text().splitlines()]
        self.assertEqual([line["type"] for line in lines], ["manifest", "row"])
        head, rows = results.read(self.path)
        self.assertEqual(head["lmhost"], "abc")
        self.assertEqual(rows, [{"test": "gen", "tg_ts": 30.5}])

    def test_a_version_1_file_has_rows_only(self):
        self.path.parent.mkdir()
        self.path.write_text('{"test": "gen", "tg_ts": 1}\n\n{"test": "pp4096", "pp_ts": 2}\n')
        head, rows = results.read(self.path)
        self.assertIsNone(head)
        self.assertEqual([r["test"] for r in rows], ["gen", "pp4096"])


class ManifestTest(unittest.TestCase):
    def test_records_code_settings_build_model_and_system(self):
        cfg = config.parse('[models.a]\nfile = "a"\nengine = "llama"\n')
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "m.gguf"
            model.write_bytes(b"x" * 10)
            build = Path(tmp) / "b1-2026"
            build.mkdir()
            (build / "build-info.json").write_text('{"commit": "0123456789abc"}')
            with (
                mock.patch.object(results, "lmhost_commit", return_value="65e74a6"),
                mock.patch.object(results.builds, "rocm_versions", return_value={"rocm-runtime": "7.2"}),
                mock.patch.object(
                    results.builds, "package_versions", return_value={"mesa-vulkan-drivers": "26.2.8-1.fc45"}
                ),
                mock.patch.object(results.gpu, "device", return_value=None),
                mock.patch.object(results, "opencode_version", return_value="2.6.6"),
            ):
                head = results.manifest(cfg, build, model, label="x")
        self.assertEqual((head["type"], head["schema"], head["lmhost"]), ("manifest", 2, "65e74a6"))
        self.assertEqual(head["settings"], results.settings_hash(cfg))
        self.assertNotEqual(head["settings"], results.settings_hash(config.parse("")))
        self.assertEqual((head["build"], head["build_commit"]), ("b1-2026", "0123456789abc"))
        self.assertEqual((head["model_file"], head["model_bytes"]), ("m.gguf", 10))
        self.assertEqual((head["rocm"], head["mesa"], head["opencode"]), ("7.2", "26.2.8-1.fc45", "2.6.6"))
        self.assertEqual(head["label"], "x")
        self.assertIn("memavailable_gib", head)
        self.assertEqual(len(head["load"]), 3)

    def test_gpu_clock_and_temperature_from_sysfs(self):
        with tempfile.TemporaryDirectory() as tmp:
            dev = Path(tmp)
            (dev / "pp_dpm_sclk").write_text("0: 500Mhz\n1: 2589Mhz *\n")
            (dev / "hwmon/hwmon2").mkdir(parents=True)
            (dev / "hwmon/hwmon2/temp1_input").write_text("47000\n")
            with mock.patch.object(results.gpu, "device", return_value=dev):
                self.assertEqual(results.gpu_state(), {"gpu_sclk": "2589Mhz", "gpu_temp_c": 47.0})


if __name__ == "__main__":
    unittest.main()
