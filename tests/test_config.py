import re
import unittest

from lmhost import config
from lmhost.config import ConfigError
from reference import REFERENCE


class ParseTest(unittest.TestCase):
    def error(self, text):
        with self.assertRaises(ConfigError) as caught:
            config.parse(text)
        return caught.exception

    def test_empty_file_gives_defaults_and_no_preset(self):
        cfg = config.parse("")
        self.assertEqual(cfg, config.DEFAULTS)
        self.assertIsNone(config.model_for(cfg, "llama"))
        with self.assertRaisesRegex(RuntimeError, "no model preset"):
            config.selected(cfg)
        self.assertEqual(self.error('model = "a"\n').message, "model = 'a' names no [models.a] preset")

    def test_values_override_defaults(self):
        cfg = config.parse('[llama]\nthreads = 4\nextra_args = ["--mlock"]\n')
        self.assertEqual(cfg["llama"]["threads"], 4)
        self.assertEqual(cfg["llama"]["extra_args"], ["--mlock"])
        self.assertEqual(cfg["llama"]["ubatch"], 2048)

    def test_unknown_key_has_its_line(self):
        e = self.error('model = "qwen4"\n\n[llama]\nthreads = 6\nthred = 4\n')
        self.assertEqual((e.message, e.line), ("unknown setting: llama.thred", 5))

    def test_unknown_table_has_its_line(self):
        e = self.error("\n[lama]\nthreads = 6\n")
        self.assertEqual((e.message, e.line), ("unknown setting: lama", 2))

    def test_wrong_type(self):
        e = self.error('[models.a]\nfile = "a"\nengine = "llama"\ncontext = "32k"\n')
        self.assertEqual((e.message, e.line), ("models.a.context must be an integer", 4))
        self.assertIn("list of strings", self.error("[strata]\nextra_args = [1]\n").message)
        self.assertIn('must be "auto" or an integer', self.error("[llama]\nthreads = true\n").message)
        self.assertEqual(
            self.error('[llama]\nbackend = "cuda"\n').message, "llama.backend must be rocm or vulkan"
        )

    def test_values_are_checked(self):
        self.assertIn("one of", self.error('[models.a]\nfile = "a"\nengine = "vllm"\n').message)
        self.assertIn("IP:PORT", self.error('[service]\nlisten = "8080"\n').message)
        self.assertIn("IP:PORT", self.error('[service]\nlisten = "localhost:8080"\n').message)
        self.assertIn("time", self.error('[service]\nidle_stop = "soon"\n').message)
        self.assertIn("time", self.error('[service]\nidle_stop = "0"\n').message)
        self.assertIn("weekly or off", self.error('[updates]\ncheck = "daily"\n').message)
        self.assertIn("int8 or fp16", self.error('[strata]\nkv = "q4_0"\n').message)
        self.assertIn("at least 2", self.error("[updates]\nkeep_builds = 1\n").message)
        for value in ("15min", "900", "90sec", "30m", "1h30min", "2d"):
            self.assertEqual(
                config.parse(f'[service]\nidle_stop = "{value}"\n')["service"]["idle_stop"], value
            )
        self.assertIn("at least 1", self.error("[llama]\nthreads = 0\n").message)
        self.assertIn(
            '"auto" or an integer',
            self.error('[models.a]\nfile = "a"\nengine = "llama"\ncpu_moe_layers = true\n').message,
        )
        self.assertIn("unknown setting: llama.cpu_moe", self.error("[llama]\ncpu_moe = 3\n").message)

    def test_model_must_name_a_preset(self):
        e = self.error('model = "b"\n[models.a]\nfile = "a"\nengine = "llama"\n')
        self.assertEqual((e.message, e.line), ("model = 'b' names no [models.b] preset", 1))

    def test_without_model_the_first_preset_is_selected(self):
        cfg = config.parse(
            '[models.a]\nfile = "a"\nengine = "llama"\n[models.b]\nfile = "b"\nengine = "llama"\n'
        )
        self.assertEqual(config.selected(cfg)["id"], "a")

    def test_malformed_tables_are_errors(self):
        self.assertIn("must be a table", self.error("strata = 3\n").message)
        self.assertIn("must be a table", self.error("models = 3\n").message)

    def test_preset_names_are_unique(self):
        e = self.error(
            'model = "a"\n[models.a]\nfile = "a"\nengine = "llama"\nname = "b"\n'
            '[models.b]\nfile = "b"\nengine = "llama"\n'
        )
        self.assertIn("two presets have the name 'b'", e.message)

    def test_syntax_error_has_its_line(self):
        self.assertEqual(self.error('model = "qwen4"\n[llama\n').line, 2)

    def test_starting_file_gives_the_defaults(self):
        text = config.starting_file()
        defaults = config.parse("")
        self.assertEqual(config.parse(text), defaults)
        self.assertEqual(config.parse(re.sub(r"(?m)^# (?=\w+ =)", "", text)), defaults)

    def test_render_round_trips(self):
        cfg = config.parse('[llama]\nextra_args = ["-v", "a b"]\n')
        self.assertEqual(config.parse(config.render(cfg)), cfg)


class SetValueTest(unittest.TestCase):
    def test_replaces_existing_line_and_keeps_the_rest(self):
        presets = '[models.a]\nfile = "a"\nengine = "llama"\n[models.b]\nfile = "b"\nengine = "llama"\n'
        text = '# mine\nmodel = "a"  # note\n\n' + presets
        want = '# mine\nmodel = "b"\n\n' + presets
        self.assertEqual(config.set_model(text, "b"), want)

    def test_uncomments_or_adds_the_line(self):
        text = config.set_model(config.starting_file(), "qwen4")
        self.assertEqual(text.count("model ="), 1)
        text = config.set_model(
            '[models.a]\nfile = "a"\nengine = "llama"\n[models.b]\nfile = "b"\nengine = "llama"\n', "b"
        )
        self.assertEqual(config.parse(text)["model"], "b")

    def test_set_value_in_a_table(self):
        text = "[llama]\n# threads = 2\n"
        text = config.set_value(text, "llama", "threads", 4)
        text = config.set_value(text, "strata", "cache_mib", 512)
        cfg = config.parse(text)
        self.assertEqual((cfg["llama"]["threads"], cfg["strata"]["cache_mib"]), (4, 512))
        self.assertEqual(text.count("threads ="), 1)

    def test_set_value_after_a_last_header_without_newline(self):
        self.assertEqual(
            config.parse(config.set_value("[llama]", "llama", "threads", 2))["llama"]["threads"], 2
        )


PRESETS = """
model = "small"

[models.small]
file = "~/m/small.gguf"
engine = "llama"
context = 16384

[models.qwen4]
file = "~/m/qwen4.gguf"
name = "qwen4-35b-a3b"
engine = "strata"
context = 131072
thinking = true
cpu_moe_layers = 36
"""


class PresetTest(unittest.TestCase):
    def test_presets_fill_their_defaults(self):
        cfg = config.parse(PRESETS)
        self.assertEqual(
            config.selected(cfg),
            {
                "id": "small",
                "file": "~/m/small.gguf",
                "name": "small",
                "engine": "llama",
                "context": 16384,
                "thinking": False,
                "cpu_moe_layers": "auto",
            },
        )
        self.assertEqual(config.context(cfg), 16384)

    def test_each_engine_has_its_model(self):
        cfg = config.parse(PRESETS)
        self.assertEqual(config.model_for(cfg, "llama")["id"], "small")
        self.assertEqual(config.model_for(cfg, "strata")["id"], "qwen4")
        cfg = config.parse(PRESETS.replace('"small"', '"qwen4"', 1))
        self.assertEqual(config.model_for(cfg, "llama")["id"], "small")
        only_strata = config.parse(REFERENCE)
        llama = config.model_for(only_strata, "llama")
        self.assertEqual((llama["id"], llama["engine"], llama["context"]), ("qwen4", "llama", 32768))
        self.assertIsNone(
            config.model_for(config.parse('[models.a]\nfile = "a"\nengine = "llama"\n'), "strata")
        )

    def test_preset_errors_have_their_line(self):
        with self.assertRaises(config.ConfigError) as e:
            config.parse('[models.x]\nengine = "llama"\ncontext = 4096\n')
        self.assertIn("models.x.file is needed", e.exception.message)
        with self.assertRaises(config.ConfigError) as e:
            config.parse('model = "x"\n[models.x]\nfile = "a"\n')
        self.assertIn("models.x.engine is needed", e.exception.message)
        with self.assertRaises(config.ConfigError) as e:
            config.parse('[models.x]\nfile = "a"\nengine = "llama"\n[models.y]\nfile = "b"\n')
        self.assertIn("models.y.engine is needed", e.exception.message)
        with self.assertRaises(config.ConfigError) as e:
            config.parse('[models.x]\nfile = "a"\nengine = "llama"\nthreds = 4\n')
        self.assertEqual((e.exception.message, e.exception.line), ("unknown setting: models.x.threds", 4))
        with self.assertRaises(config.ConfigError) as e:
            config.parse('[models.x]\nfile = "a"\nengine = "llama"\ncontext = 100\n')
        self.assertEqual(
            (e.exception.message, e.exception.line), ("models.x.context must be at least 512", 4)
        )

    def test_presets_round_trip(self):
        cfg = config.parse(PRESETS)
        self.assertEqual(config.parse(config.render(cfg)), cfg)


class PortTest(unittest.TestCase):
    def test_engine_port_follows_listen_port(self):
        self.assertEqual(config.engine_port(config.parse('[service]\nlisten = "127.0.0.1:9000"\n')), 9001)


if __name__ == "__main__":
    unittest.main()
