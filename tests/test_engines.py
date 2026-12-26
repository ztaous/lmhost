import unittest
from pathlib import Path

from lmhost import config, engines, paths

MODEL = str(Path.home() / "models/Qwen/Qwen4/Qwen4-35B-A3B-Q4_K_M.gguf")
DEFAULTS = config.parse("")
QWEN4 = config.selected(DEFAULTS)
QWEN4_ON_LLAMA = config.model_for(DEFAULTS, "llama")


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
                "-t",
                "6",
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


if __name__ == "__main__":
    unittest.main()
