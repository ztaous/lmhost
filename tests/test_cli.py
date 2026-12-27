import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lmhost import cli, config, jsonc, opencode, paths
from test_gguf import META, TENSORS, model_file


class SettingsFile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.path = self.dir / "config.toml"
        patches = [
            mock.patch.object(paths, "CONFIG", self.path),
            mock.patch.object(paths, "OPENCODE", self.dir / "opencode"),
            mock.patch.object(cli, "engine_running", lambda: False),
            mock.patch.object(cli.service, "installed", lambda: False),
            mock.patch("sys.stdout", new_callable=io.StringIO),
            mock.patch("sys.stderr", new_callable=io.StringIO),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)


class EditConfigTest(SettingsFile):
    def editor(self, script):
        editor = self.dir / "editor.sh"
        editor.write_text(f"#!/bin/sh\n{script}\n")
        editor.chmod(0o755)
        return mock.patch.dict(os.environ, {"VISUAL": f"{editor} --wait", "EDITOR": ""})

    def test_an_invalid_file_opens_and_can_be_fixed(self):
        self.path.write_text("[llama]\nthred = 4\n")
        with self.editor('sed -i "s/thred/threads/" "$2"'):
            self.assertEqual(cli.main(["config", "edit"]), 0)
        self.assertEqual(config.load(self.path)["llama"]["threads"], 4)

    def test_an_engine_setting_unloads_the_model_without_asking(self):
        self.path.write_text("[llama]\nthreads = 4\n")
        with (
            mock.patch.object(cli, "engine_running", return_value=True),
            mock.patch.object(cli.service, "stop") as stop,
            mock.patch.object(cli, "ask") as ask,
        ):
            with self.editor('sed -i "s/threads = 4/threads = 2/" "$2"'):
                self.assertEqual(cli.main(["config", "edit"]), 0)
            stop.assert_called_once()
            with self.editor('echo "[updates]" >> "$2"; echo "check = \\"off\\"" >> "$2"'):
                self.assertEqual(cli.main(["config", "edit"]), 0)
            stop.assert_called_once()
            ask.assert_not_called()

    def test_an_invalid_file_exits_2_for_show(self):
        self.path.write_text("[llama]\nthred = 4\n")
        self.assertEqual(cli.main(["config", "show"]), 2)


TWO = (
    '[models.big]\nfile = "~/m/big.gguf"\nengine = "strata"\n'
    '[models.small]\nfile = "~/m/small.gguf"\nengine = "llama"\n'
)


class ModelTest(SettingsFile):
    def run_cli(self, *argv):
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            code = cli.main(list(argv))
        return code, out.getvalue()

    def test_list_marks_the_selected_preset(self):
        self.path.write_text('model = "small"\n' + TWO)
        for argv in (["model"], ["model", "list"]):
            code, out = self.run_cli(*argv)
            self.assertEqual(code, 0)
            lines = out.splitlines()
            self.assertEqual(lines[0].split(), ["ID", "NAME", "ENGINE", "CONTEXT", "FILE"])
            self.assertTrue(lines[2].startswith("* small"), lines)
            self.assertIn("(missing)", lines[1])

    def test_use_selects_the_preset_and_its_engine(self):
        self.path.write_text(TWO)
        self.assertEqual(self.run_cli("model", "use", "small")[0], 0)
        cfg = config.load(self.path)
        self.assertEqual((cfg["model"], config.selected(cfg)["engine"]), ("small", "llama"))
        self.assertEqual(self.run_cli("model", "use", "nope")[0], 1)

    def test_use_unloads_a_loaded_model_only_when_the_choice_changes(self):
        self.path.write_text(TWO)
        with (
            mock.patch.object(cli, "engine_running", return_value=True),
            mock.patch.object(cli.service, "stop") as stop,
        ):
            self.run_cli("model", "use", "big")
            stop.assert_not_called()
            _, out = self.run_cli("model", "use", "small")
            stop.assert_called_once()
        self.assertIn("big is unloaded; the next request loads small", out)

    def test_without_a_settings_file_there_is_no_preset(self):
        self.assertEqual(
            self.run_cli("model", "list"), (0, "no model preset: lmhost model add <file> adds one\n")
        )
        self.assertEqual(self.run_cli("model", "use", "qwen4")[0], 1)
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertEqual(cli.main(["start"]), 1)
        self.assertIn("no model preset: lmhost model add <file> adds one", err.getvalue())

    def test_a_new_preset_cannot_take_the_name_of_another(self):
        self.path.write_text('[models.mine]\nfile = "m.gguf"\nname = "small"\nengine = "llama"\n')
        file = self.dir / "s.gguf"
        file.write_bytes(model_file({**META, "general.name": "small"}, TENSORS, 400))
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertEqual(cli.main(["model", "add", str(file)]), 1)
        self.assertIn("preset mine already serves the name small: --id names the new preset", err.getvalue())

    def test_the_first_preset_added_is_selected(self):
        file = self.dir / "Small-Model.Q4_K_M.gguf"
        file.write_bytes(model_file({**META, "general.name": "Small Model"}, TENSORS, 400))
        code, out = self.run_cli("model", "add", str(file))
        self.assertEqual(code, 0)
        self.assertIn("The OpenCode entry changed", out)
        cfg = config.load(self.path)
        self.assertEqual(
            config.preset(cfg, "small-model"),
            {
                "id": "small-model",
                "file": str(file),
                "name": "small-model",
                "engine": "llama",
                "context": 8192,
                "thinking": True,
                "cpu_moe_layers": "auto",
            },
        )
        self.assertEqual(cfg["model"], "small-model")
        self.assertIn("it is the selected preset", out)
        self.assertEqual(self.run_cli("model", "add", str(file))[0], 1)
        self.assertEqual(self.run_cli("model", "add", str(file), "--id", "small")[0], 0)
        qwen4 = self.dir / "q.gguf"
        qwen4.write_bytes(model_file({**META, "general.name": "Qwen4 35B A3B"}, TENSORS, 400))
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertEqual(cli.main(["model", "add", str(qwen4), "--id", "small-model"]), 1)
        self.assertIn("preset small-model exists", err.getvalue())
        self.assertIn(
            "lmhost model use qwen4-35b-a3b selects it", self.run_cli("model", "add", str(qwen4))[1]
        )
        self.assertEqual(list(config.load(self.path)["models"]), ["small-model", "small", "qwen4-35b-a3b"])

    def test_add_to_a_file_without_presets_keeps_its_settings(self):
        file = self.dir / "s.gguf"
        file.write_bytes(model_file(META, TENSORS, 400))
        self.path.write_text("[llama]\nthreads = 4\n")
        self.assertEqual(self.run_cli("model", "add", str(file), "--id", "s")[0], 0)
        cfg = config.load(self.path)
        self.assertEqual((list(cfg["models"]), cfg["model"], cfg["llama"]["threads"]), (["s"], "s", 4))

    def test_add_chooses_strata_only_for_the_model_it_runs(self):
        file = self.dir / "q.gguf"
        meta = {
            "general.architecture": "qwen4exp",
            "qwen4exp.block_count": 41,
            "qwen4exp.expert_count": 256,
            "general.file_type": 15,
        }
        file.write_bytes(model_file(meta, TENSORS, 400))
        self.path.write_text("")
        self.assertEqual(self.run_cli("model", "add", str(file), "--id", "q")[0], 0)
        self.assertEqual(self.run_cli("model", "add", str(file), "--id", "ql", "--engine", "llama")[0], 0)
        cfg = config.load(self.path)
        q, ql = config.preset(cfg, "q"), config.preset(cfg, "ql")
        self.assertEqual((q["engine"], q["context"], q["cpu_moe_layers"]), ("strata", 131072, 36))
        self.assertEqual((ql["engine"], ql["cpu_moe_layers"]), ("llama", 36))
        small = self.dir / "small.gguf"
        small.write_bytes(model_file(META, TENSORS, 400))
        self.assertEqual(self.run_cli("model", "add", str(small), "--engine", "strata")[0], 1)

    def test_add_refuses_a_short_file_or_a_projector(self):
        cut, projector = self.dir / "cut.gguf", self.dir / "mmproj.gguf"
        cut.write_bytes(model_file(META, TENSORS, 100))
        projector.write_bytes(model_file({**META, "general.type": "mmproj"}, TENSORS, 400))
        self.path.write_text("")
        for file in (cut, projector):
            self.assertEqual(self.run_cli("model", "add", str(file))[0], 1)
        self.assertEqual(list(config.load(self.path)["models"]), [])

    def test_remove_deletes_the_preset_but_not_the_selected_one(self):
        self.path.write_text('model = "small"\n' + TWO + "[llama]\nthreads = 4\n")
        self.assertEqual(self.run_cli("model", "remove", "small")[0], 1)
        code, out = self.run_cli("model", "remove", "big")
        self.assertEqual(code, 0)
        self.assertIn("The OpenCode entry changed", out)
        cfg = config.load(self.path)
        self.assertEqual((list(cfg["models"]), cfg["llama"]["threads"]), (["small"], 4))
        self.assertEqual(self.run_cli("model", "remove", "big")[0], 1)

    def test_remove_keeps_the_comments_of_the_next_table(self):
        self.path.write_text('model = "small"\n' + TWO + "\n# my tuning\n[llama]\nthreads = 4\n")
        self.assertEqual(self.run_cli("model", "remove", "small")[0], 1)
        self.path.write_text('model = "big"\n' + TWO + "\n# my tuning\n[llama]\nthreads = 4\n")
        self.assertEqual(self.run_cli("model", "remove", "small")[0], 0)
        self.assertIn("# my tuning\n[llama]", self.path.read_text())


class EngineTest(SettingsFile):
    def setUp(self):
        super().setUp()
        self.path.write_text(TWO)
        self.addCleanup(mock.patch.stopall)
        self.stop = mock.patch.object(cli.service, "stop").start()
        self.out = mock.patch("sys.stdout", new_callable=io.StringIO).start()

    def test_install_builds_the_tested_version_by_default(self):
        install = mock.patch.object(cli.updates, "install", return_value=True).start()
        self.assertEqual(cli.main(["engine", "install", "llama"]), 0)
        install.assert_called_once_with(mock.ANY, "llama", cli.builds.KNOWN_GOOD["llama"])
        install.return_value = False
        self.assertEqual(cli.main(["engine", "install", "strata", "--version", "v1"]), 1)
        install.assert_called_with(mock.ANY, "strata", "v1")

    def test_update_covers_installed_engines_and_rebuild_takes_the_selected_engine(self):
        update = mock.patch.object(cli.updates, "update", return_value=True).start()
        mock.patch.object(cli.builds, "current", lambda e: Path("b") if e == "llama" else None).start()
        self.assertEqual(cli.main(["engine", "update"]), 0)
        update.assert_called_once_with(mock.ANY, "llama")
        update.reset_mock()
        self.assertEqual(cli.main(["engine", "update", "--rebuild"]), 0)
        update.assert_called_once_with(mock.ANY, "strata", rebuild=True)
        update.return_value = False
        self.assertEqual(cli.main(["engine", "update", "strata"]), 1)

    def test_check_only_lists_releases(self):
        check = mock.patch.object(cli.updates, "check", return_value=["llama b9"]).start()
        notify = mock.patch.object(cli.updates, "notify").start()
        update = mock.patch.object(cli.updates, "update").start()
        self.assertEqual(cli.main(["engine", "update", "--check", "--notify"]), 0)
        check.assert_called_once_with(mock.ANY, list(cli.builds.KNOWN_GOOD))
        notify.assert_called_once_with(["llama b9"])
        update.assert_not_called()

    def test_rollback_switches_and_unloads_the_selected_engine(self):
        old = self.dir / "b1"
        mock.patch.object(cli.builds, "previous", return_value=old).start()
        switch = mock.patch.object(cli.builds, "switch").start()
        mock.patch.object(cli.builds, "info", return_value={"conversion": "c"}).start()
        mock.patch.object(cli.strata, "ready", return_value=True).start()
        with mock.patch.object(cli, "engine_running", return_value=True):
            self.assertEqual(cli.main(["engine", "rollback", "llama"]), 0)
            self.stop.assert_not_called()
            self.assertEqual(cli.main(["engine", "rollback", "strata"]), 0)
            self.stop.assert_called_once()
        switch.assert_called_with("strata", old)
        self.path.write_text("")
        self.assertEqual(cli.main(["engine", "rollback", "llama"]), 0)

    def test_test_runs_the_selftest_on_the_current_build(self):
        built = self.dir / "llama-build"
        mock.patch.object(cli.builds, "current", return_value=built).start()
        run = mock.patch.object(cli.selftest, "run", return_value={"passed": True}).start()
        self.assertEqual(cli.main(["engine", "test", "llama"]), 0)
        run.assert_called_once_with(mock.ANY, "llama", built)
        run.return_value = {"passed": False}
        self.assertEqual(cli.main(["engine", "test"]), 1)
        run.assert_called_with(mock.ANY, "strata", built)

    def test_list_names_the_install_command_without_builds(self):
        mock.patch.object(cli.builds, "finished", return_value=[]).start()
        self.assertEqual(cli.main(["engine"]), 0)
        self.assertIn("not installed: lmhost engine install llama", self.out.getvalue())


class UninstallTest(SettingsFile):
    def test_uninstall_removes_the_tool_and_keeps_the_settings(self):
        tool, app = self.dir / "lmhost", self.dir / "app"
        tool.write_text("")
        app.mkdir()
        self.path.write_text("")
        with (
            mock.patch.multiple(cli.paths, BIN=tool, APP=app),
            mock.patch.object(cli, "ask", return_value=True),
            mock.patch.object(cli.service, "uninstall") as units,
        ):
            self.assertEqual(cli.main(["uninstall"]), 0)
        units.assert_called_once()
        self.assertFalse(tool.exists() or app.exists())
        self.assertTrue(cli.paths.CONFIG.exists())


class OpenCodeTest(SettingsFile):
    def setUp(self):
        super().setUp()
        self.file = self.dir / "opencode" / "opencode.jsonc"
        self.file.parent.mkdir()
        self.file.write_text('{\n  // mine\n  "theme": "x"\n}\n')

    def entry(self):
        return jsonc.get(jsonc.loads(self.file.read_text()), opencode.PATH)

    def test_install_then_model_add_keeps_the_entry_current_and_remove_takes_it_out(self):
        self.assertEqual(cli.main(["opencode", "install"]), 0)
        self.assertEqual(self.entry()["models"], {})
        self.assertIn("the entry lists no models: no model preset: lmhost model add", sys.stdout.getvalue())
        model = self.dir / "small.gguf"
        model.write_bytes(model_file({**META, "general.name": "small"}, TENSORS, 400))
        self.assertEqual(cli.main(["model", "add", str(model)]), 0)
        self.assertIn("small", self.entry()["models"])
        self.assertIn("updated providers.lmhost", sys.stdout.getvalue())
        self.assertEqual(cli.main(["opencode", "remove"]), 0)
        self.assertEqual(self.file.read_text(), '{\n  // mine\n  "theme": "x"\n}\n')

    def test_without_install_changes_only_print_a_hint(self):
        model = self.dir / "small.gguf"
        model.write_bytes(model_file({**META, "general.name": "small"}, TENSORS, 400))
        self.assertEqual(cli.main(["model", "add", str(model)]), 0)
        self.assertIsNone(self.entry())
        self.assertIn("The OpenCode entry changed: lmhost opencode shows it", sys.stdout.getvalue())

    def test_a_linked_file_is_never_written(self):
        real = self.dir / "dotfiles.jsonc"
        real.write_text("{}\n")
        self.file.unlink()
        self.file.symlink_to(real)
        self.assertEqual(cli.main(["opencode", "install"]), 1)
        self.assertEqual(real.read_text(), "{}\n")
        self.assertIn('"lmhost": {', sys.stdout.getvalue())
        self.assertIn("is a link to", sys.stderr.getvalue())

    def test_an_unreadable_entry_does_not_stop_model_add(self):
        cli.main(["opencode", "install"])
        self.file.write_text('{"providers": {"lmhost": {}}, "x": }')
        model = self.dir / "small.gguf"
        model.write_bytes(model_file({**META, "general.name": "small"}, TENSORS, 400))
        self.assertEqual(cli.main(["model", "add", str(model)]), 0)
        self.assertIn("could not update the OpenCode entry", sys.stdout.getvalue())

    def test_show_says_where_the_entry_goes(self):
        self.assertEqual(cli.main(["opencode"]), 0)
        self.assertIn('"lmhost": {', sys.stdout.getvalue())
        self.assertIn("lmhost opencode install adds providers.lmhost", sys.stderr.getvalue())
        cli.main(["opencode", "install"])
        cli.main(["opencode", "show"])
        self.assertIn("lmhost keeps providers.lmhost", sys.stderr.getvalue())

    def test_uninstall_removes_a_managed_entry(self):
        cli.main(["opencode", "install"])
        with (
            mock.patch.multiple(cli.paths, BIN=self.dir / "lmhost", APP=self.dir / "app"),
            mock.patch.object(cli, "ask", return_value=True),
            mock.patch.object(cli.service, "uninstall"),
        ):
            self.assertEqual(cli.main(["uninstall"]), 0)
        self.assertIsNone(self.entry())
        self.assertIn("removed providers.lmhost", sys.stdout.getvalue())


class HelpTest(unittest.TestCase):
    def test_help_groups_the_commands_by_what_they_act_on(self):
        text = cli.parser().format_help()
        groups, group = {}, None
        for line in text.splitlines():
            if line in ("Service", "Models", "Engines", "Setup"):
                group = groups.setdefault(line, [])
            elif group is not None and line.startswith("  ") and line.split():
                group.append(line.split()[0])
        self.assertEqual(
            groups,
            {
                "Service": ["status", "start", "stop", "logs"],
                "Models": ["model"],
                "Engines": ["engine"],
                "Setup": ["config", "opencode", "doctor", "uninstall"],
            },
        )
        self.assertNotRegex(text, r"(?m)^  serve\b")

    def test_each_command_lists_its_actions(self):
        for command, actions in (
            ("model", ["list", "use", "add", "remove"]),
            ("engine", ["list", "install", "update", "rollback", "test"]),
            ("config", ["show", "edit", "path"]),
            ("opencode", ["show", "install", "remove"]),
        ):
            with mock.patch("sys.stdout", new_callable=io.StringIO) as out, self.assertRaises(SystemExit):
                cli.main([command, "-h"])
            listed = [line.split()[0] for line in out.getvalue().splitlines() if re.match(r"    \S", line)]
            self.assertEqual(listed, actions)

    def test_serve_still_runs(self):
        self.assertIs(cli.parser().parse_args(["serve"]).run, cli.serve)


if __name__ == "__main__":
    unittest.main()
