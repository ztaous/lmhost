import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lmhost import config, engines, paths
from reference import GFX1032, REFERENCE

MODEL = str(Path.home() / "models/Qwen/Qwen4/Qwen4-35B-A3B-Q4_K_M.gguf")
DEFAULTS = config.parse(REFERENCE)
QWEN4 = config.selected(DEFAULTS)
QWEN4_ON_LLAMA = config.model_for(DEFAULTS, "llama")


@GFX1032
class EngineArgsTest(unittest.TestCase):
    def test_llama_defaults_match_the_measured_placement(self):
        argv = engines.llama_argv(DEFAULTS, QWEN4_ON_LLAMA, Path("/b"), 8081)
        self.assertEqual(
            argv,
            [
                "/b/bin/llama-server",
                "-m",
                MODEL,
                "--alias",
                "qwen4-35b-a3b",
                "--host",
                "127.0.0.1",
                "--port",
                "8081",
                "-ub",
                "2048",
                "-b",
                "2048",
                "-fa",
                "on",
                "-c",
                "32768",
                "-np",
                "1",
                "--cache-ram",
                "2048",
                "-ngl",
                "99",
                "--n-cpu-moe",
                "36",
                "--jinja",
            ],
        )

    def test_auto_placement_leaves_the_fit_to_llama_cpp(self):
        cfg = config.parse('[models.a]\nfile = "a"\nengine = "llama"\ncpu_moe_layers = "auto"\n')
        argv = engines.llama_argv(cfg, config.selected(cfg), Path("/b"), 8081)
        self.assertNotIn("-ngl", argv)
        self.assertNotIn("--n-cpu-moe", argv)

    def test_strata_defaults_match_the_measured_setup(self):
        conf = engines.strata_config(DEFAULTS, QWEN4, Path("/b"), Path("/d"), 8081)
        self.assertEqual(
            conf["args"],
            [
                "--pack",
                "/d/pack",
                "--native",
                "/d/trunk40.gguf",
                "--native-dense-gguf",
                "/d/trunk40.gguf",
                "--ple-gguf",
                MODEL,
                "--expert-profile",
                "/d/expert-profile-40x256.bin",
                "--expert-cache",
                "auto",
                "--prefill",
                "4096",
                "--vram-reserve-mib",
                "512",
                "--kv",
                "int8",
                "--spec",
                "2",
                "--max-context",
                "131072",
                "--mmap-experts",
                "--conversation-cache-mib",
                "2048",
            ],
        )
        self.assertEqual((conf["exe"], conf["cwd"], conf["port"]), ("/b/strata", "/b/terminal", 8081))
        self.assertEqual(conf["aliases"], ["qwen4-35b-a3b"])
        self.assertEqual(conf["env"], {"HSA_OVERRIDE_GFX_VERSION": "10.3.0"})
        self.assertEqual(conf["log"], str(paths.LOGS / "strata.log"))

    def test_settings_reach_the_engines(self):
        cfg = config.parse(
            '[llama]\nthreads = 4\nextra_args = ["--mlock"]\n'
            '[strata]\ncache_mib = 512\nkv = "fp16"\n[gpu]\nhsa_override = ""\n'
            '[models.a]\nfile = "a"\ncontext = 16384\nengine = "strata"\n'
        )
        argv = engines.llama_argv(cfg, config.selected(cfg), Path("/b"), 8081)
        self.assertEqual(argv[argv.index("-t") + 1], "4")
        self.assertEqual(argv[argv.index("-c") + 1], "16384")
        self.assertEqual(argv[-1], "--mlock")
        conf = engines.strata_config(cfg, config.selected(cfg), Path("/b"), Path("/d"), 8081)
        self.assertEqual(conf["args"][conf["args"].index("--max-context") + 1], "16384")
        self.assertEqual(conf["args"][conf["args"].index("--conversation-cache-mib") + 1], "512")
        self.assertEqual(conf["args"][conf["args"].index("--kv") + 1], "fp16")
        self.assertEqual(conf["env"], {})


@GFX1032
class LaunchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.model = self.dir / "m.gguf"
        self.model.write_bytes(b"m" * 4096)
        for patcher in (
            mock.patch.object(paths, "LOGS", self.dir / "logs"),
            mock.patch.object(paths, "MODELS", self.dir / "models"),
            mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.dir / "run")}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def settings(self, engine):
        return config.parse(f'[models.a]\nfile = "{self.model}"\nengine = "{engine}"\nname = "a"\n')

    def test_a_missing_model_file_stops_the_start(self):
        cfg = config.parse('[models.a]\nfile = "/nonexistent/m.gguf"\nengine = "llama"\n')
        with self.assertRaisesRegex(engines.LlmError, "model file not found"):
            engines.launch(cfg, config.selected(cfg), Path("/b"), 8081)

    def test_llama_drops_the_strata_data_and_reads_its_own_file(self):
        cfg = self.settings("llama")
        other = self.dir / "strata-data"
        other.mkdir()
        (other / "trunk40.gguf").write_bytes(b"t")
        with (
            mock.patch.object(engines, "strata_data", return_value=other),
            mock.patch.object(engines, "drop_cache") as drop,
            mock.patch.object(engines, "read_through") as read,
        ):
            argv, cwd = engines.launch(cfg, config.selected(cfg), Path("/b"), 8081)
        drop.assert_called_once_with(other / "trunk40.gguf")
        read.assert_called_once_with(self.model)
        self.assertEqual((argv[0], cwd), ("/b/bin/llama-server", None))

    def test_strata_needs_the_converted_model(self):
        cfg = self.settings("strata")
        build = self.dir / "build"
        build.mkdir()
        (build / "build-info.json").write_text(json.dumps({"conversion": "c1", "ref": "v0.2.41"}))
        with self.assertRaisesRegex(
            engines.LlmError, "not converted for this build: run lmhost engine install"
        ):
            engines.launch(cfg, config.selected(cfg), build, 8081)

    def test_strata_writes_its_config_and_reads_the_trunk(self):
        cfg = self.settings("strata")
        build = self.dir / "build"
        build.mkdir()
        (build / "build-info.json").write_text(json.dumps({"conversion": "c1", "ref": "v0.2.41"}))
        data = engines.strata.data_dir(config.selected(cfg), {"conversion": "c1"})
        data.mkdir(parents=True)
        (data / engines.strata.DONE).touch()
        (data / engines.strata.TRUNK).write_bytes(b"t" * 100)
        argv, cwd = engines.launch(cfg, config.selected(cfg), build, 8081, name="test-strata")
        self.assertEqual(argv[1:3], ["-m", "serve.server"])
        self.assertEqual(argv[-2:], ["--port", "8081"])
        self.assertEqual(cwd, build / "terminal")
        conf = json.loads((self.dir / "run/lmhost/test-strata.json").read_text())
        self.assertEqual((conf["port"], conf["aliases"]), (8081, ["a"]))

    def test_serve_execs_the_current_build_with_the_gpu_settings(self):
        with (
            mock.patch.object(engines.builds, "require_current", return_value=Path("/b")),
            mock.patch.object(engines, "launch", return_value=(["/b/bin/llama-server", "-m", "x"], "/tmp")),
            mock.patch.object(engines.os, "chdir") as chdir,
            mock.patch.object(engines.os, "execve") as execve,
        ):
            engines.serve(self.settings("llama"))
        chdir.assert_called_once_with("/tmp")
        path, argv, env = execve.call_args.args
        self.assertEqual((path, argv), ("/b/bin/llama-server", ["/b/bin/llama-server", "-m", "x"]))
        self.assertEqual(env["HSA_OVERRIDE_GFX_VERSION"], "10.3.0")

    def test_vulkan_builds_run_without_the_hsa_override(self):
        build = self.dir / "build"
        build.mkdir()
        cfg = config.parse(REFERENCE)
        self.assertEqual(engines.gpu_env(cfg, build), {"HSA_OVERRIDE_GFX_VERSION": "10.3.0"})
        (build / "build-info.json").write_text(json.dumps({"backend": "vulkan"}))
        self.assertEqual(engines.gpu_env(cfg, build), {})
        self.assertEqual(engines.gpu_env(config.parse('[gpu]\nhsa_override = ""\n'), self.dir), {})

    def test_a_build_runs_with_the_override_of_its_own_target(self):
        build = self.dir / "build"
        build.mkdir()
        (build / "build-info.json").write_text(json.dumps({"gpu_target": "gfx1032"}))
        self.assertEqual(engines.gpu_env(config.parse(REFERENCE), build), {})

    def test_strata_page_cache_files_are_the_converted_files(self):
        cfg = config.parse(f'[models.a]\nfile = "{self.model}"\nengine = "strata"\n')
        build = self.dir / "build"
        build.mkdir()
        (build / "build-info.json").write_text(json.dumps({"conversion": "c1"}))
        data = engines.strata.data_dir(config.selected(cfg), {"conversion": "c1"})
        (data / "pack" / "experts").mkdir(parents=True)
        (data / engines.strata.TRUNK).write_bytes(b"t" * 100)
        (data / "pack" / "a.bin").write_bytes(b"p" * 30)
        (data / "pack" / "experts" / "b.bin").write_bytes(b"p" * 20)
        files = engines.page_cache_files(cfg, config.selected(cfg), build)
        expected = [data / engines.strata.TRUNK, data / "pack/a.bin", data / "pack/experts/b.bin"]
        self.assertEqual(sorted(files), sorted(expected))

    def test_page_cache_helpers_read_and_drop_a_file(self):
        engines.read_through(self.model)
        engines.drop_cache(self.model)
        engines.drop_cache(self.dir / "missing")

    def test_strata_data_needs_a_build_and_a_strata_preset(self):
        with mock.patch.object(engines.builds, "current", return_value=None):
            self.assertIsNone(engines.strata_data(DEFAULTS))


if __name__ == "__main__":
    unittest.main()
