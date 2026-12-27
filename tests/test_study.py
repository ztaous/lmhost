import io
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_measure import FAKE, fake_sysfs, free_ports

from lmhost import config, report, results, study

STUDY = """
name = "threads"
preset = "quick"
blocks = 2
[[variants]]
label = "t4"
settings = { llama = { threads = 4 } }
[[variants]]
label = "t6"
settings = { llama = { threads = 6 } }
"""


class LoadTest(unittest.TestCase):
    def load(self, text):
        with tempfile.NamedTemporaryFile("w", suffix=".toml") as f:
            f.write(text)
            f.flush()
            return study.load(f.name)

    def test_defaults_and_checks(self):
        loaded = self.load('name = "x"\n[[variants]]\nlabel = "a"\n')
        self.assertEqual((loaded["preset"], loaded["blocks"]), ("standard", 3))
        with self.assertRaisesRegex(study.LlmError, "needs variants"):
            self.load('name = "x"\n')
        with self.assertRaisesRegex(study.LlmError, "preset must be one of quick, standard"):
            self.load('name = "x"\npreset = "long"\n[[variants]]\nlabel = "a"\n')
        with self.assertRaisesRegex(study.LlmError, "its own label"):
            self.load('name = "x"\n[[variants]]\nlabel = "a"\n[[variants]]\nlabel = "a"\n')
        with self.assertRaisesRegex(study.LlmError, "unknown keys hld"):
            self.load('name = "x"\n[[variants]]\nlabel = "a"\nhld = 1\n')

    def test_variants_alternate_between_blocks(self):
        pairs = study.order(["a", "b", "c"], 3)
        self.assertEqual([v for _, v in pairs], ["a", "b", "c", "c", "b", "a", "a", "b", "c"])
        self.assertEqual([b for b, _ in pairs], [1, 1, 1, 2, 2, 2, 3, 3, 3])

    def test_settings_merge_in_memory_and_are_checked(self):
        cfg = config.parse('[llama]\nthreads = 2\nubatch = 512\n[models.a]\nfile = "a"\nengine = "llama"\n')
        out = study.merged(cfg, {"llama": {"threads": 4}})
        self.assertEqual((out["llama"]["threads"], out["llama"]["ubatch"]), (4, 512))
        self.assertEqual(cfg["llama"]["threads"], 2)
        with self.assertRaises(config.ConfigError):
            study.merged(cfg, {"llama": {"threads": 0}})


class RunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.build = self.dir / "b1-1"
        self.build.mkdir()
        (self.build / "build-info.json").write_text('{"ref": "b1", "commit": "c0ffee"}')
        model = self.dir / "m.gguf"
        model.write_bytes(b"m" * 64)
        base = free_ports(3)
        self.cfg = config.parse(
            f'[service]\nlisten = "127.0.0.1:{base}"\n[models.m]\nfile = "{model}"\nengine = "llama"\n'
        )
        self.study_file = self.dir / "threads.toml"
        self.study_file.write_text(STUDY)
        gpu, stat = fake_sysfs(self.dir)
        argv = [sys.executable, str(FAKE), "--port", str(base + 2), "--gen-tps", "25"]
        self.systemctl = []
        for patcher in (
            mock.patch.object(study.paths, "LOGS", self.dir / "logs"),
            mock.patch.object(study.builds, "require_current", return_value=self.build),
            mock.patch.object(study.selftest.engines, "launch", return_value=(argv, None)),
            mock.patch.object(study.selftest.service, "systemctl", self.record),
            mock.patch.object(study.selftest.service, "active", return_value=False),
            mock.patch.object(study.bench, "gpu_sysfs", return_value=gpu),
            mock.patch.object(study.bench, "disk_stat", return_value=stat),
            mock.patch.object(results, "lmhost_commit", return_value="abc"),
            mock.patch("sys.stdout", new_callable=io.StringIO),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def record(self, *args, check=True):
        self.systemctl.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    def test_dry_run_lists_the_alternating_runs(self):
        text = study.describe(study.load(self.study_file), study.plan(study.load(self.study_file), self.cfg))
        self.assertEqual(
            text.splitlines(),
            [
                "study threads: a warm-up run and 4 runs, quick preset (gen,pp4096), about 15 min",
                "  block 1: t4 (m on b1-1)",
                "  block 1: t6 (m on b1-1)",
                "  block 2: t6 (m on b1-1)",
                "  block 2: t4 (m on b1-1)",
            ],
        )

    def test_each_run_writes_a_file_with_its_variant_and_settings(self):
        out = self.dir / "results"
        self.assertEqual(study.run(study.load(self.study_file), self.cfg, out), 0)
        files = sorted(out.glob("*.jsonl"))
        self.assertEqual(len(files), 4)
        seen = []
        for path in files:
            head, rows = results.read(path)
            seen.append((head["block"], head["variant"]))
            self.assertEqual(head["build_commit"], "c0ffee")
            self.assertEqual({(r["variant"], r["block"]) for r in rows}, {(head["variant"], head["block"])})
            self.assertEqual({r["tg_ts"] for r in rows if r["test"] == "gen"}, {25.0})
        self.assertEqual(sorted(seen), [(1, "t4"), (1, "t6"), (2, "t4"), (2, "t6")])
        settings = {results.read(p)[0]["variant"]: results.read(p)[0]["settings"] for p in files}
        self.assertNotEqual(settings["t4"], settings["t6"])
        self.assertEqual(self.systemctl[0][0], "stop")
        self.assertEqual(study.selftest.engines.launch.call_count, 5)

    def test_a_missing_build_stops_the_plan(self):
        text = STUDY.replace('label = "t6"', 'label = "t6"\nbuild = "b9-9"')
        self.study_file.write_text(text)
        with (
            mock.patch.object(study.builds, "engine_dir", return_value=self.dir),
            self.assertRaisesRegex(study.LlmError, "no finished llama build b9-9"),
        ):
            study.plan(study.load(self.study_file), self.cfg)

    def test_conditions_probe_the_hold_and_count_the_cpu_load(self):
        variant = {"hold": {"gib": 6, "kind": "compressible"}, "cpu_load": {"threads": 1}}
        with (
            mock.patch.object(study, "hold_memory", return_value=bytearray(3 << 20)) as hold,
            mock.patch.object(study, "PROBE_SECONDS", 0.01),
        ):
            with study.Conditions(variant) as conditions:
                time.sleep(0.5)
                probe, load = conditions.rows()
        hold.assert_called_once_with(6, compressible=True)
        self.assertEqual(probe["test"], "probe")
        self.assertGreater(probe["reads"], 3)
        self.assertLessEqual(probe["median_s"], probe["p95_s"])
        self.assertLessEqual(probe["p95_s"], probe["max_s"])
        self.assertEqual((load["test"], load["processes"]), ("cpu_load", 1))
        self.assertGreater(load["mops"], 0)
        self.assertEqual(study.Conditions({}).rows(), [])

    def test_a_swappiness_change_waits_for_the_user(self):
        self.study_file.write_text(STUDY.replace('label = "t6"', 'label = "t6"\nswappiness = 100'))
        values = [35, 35, 35, 100]
        asked = []

        def swappiness():
            return values[0]

        def ask(text):
            asked.append(text)
            values.pop(0)

        with (
            mock.patch.object(study.memory, "swappiness", swappiness),
            mock.patch("builtins.input", ask),
        ):
            self.assertEqual(study.run(study.load(self.study_file), self.cfg, self.dir / "results"), 0)
        self.assertEqual(len(asked), 3)
        self.assertTrue(asked[0].startswith("before t6: sudo sysctl vm.swappiness=100\n"))

    def test_each_run_reads_the_model_first_and_records_the_conditions(self):
        text = STUDY.replace('label = "t6"', 'label = "t6"\ncpu_load = { threads = 1 }')
        self.study_file.write_text(text)
        out = self.dir / "results"
        with mock.patch.object(study.engines, "read_through") as read:
            self.assertEqual(study.run(study.load(self.study_file), self.cfg, out), 0)
        self.assertEqual([c.args[0] for c in read.call_args_list], [self.dir / "m.gguf"] * 5)
        _, rows = results.read(next(out.glob("*-t6-b1.jsonl")))
        tests = [r["test"] for r in rows]
        self.assertEqual(tests[-2:], ["cpu_load", "oom_kill"])
        self.assertEqual({r["tg_ts"] for r in rows if r["test"] == "gen"}, {25.0})
        self.assertIn("| t6 | - | - |", report.tables(out))


if __name__ == "__main__":
    unittest.main()
