import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lmhost import builds, config, paths, strata
from reference import GFX1032


class StoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for patcher in (
            mock.patch.object(paths, "BUILDS", self.root / "builds"),
            mock.patch.object(paths, "MODELS", self.root / "models"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def make(self, name, built, **extra):
        build = paths.BUILDS / "llama" / name
        build.mkdir(parents=True)
        (build / builds.INFO).write_text(json.dumps({"ref": name, "built": built, **extra}))
        return build

    def test_only_folders_without_build_info_are_removed(self):
        done = self.make("b1", "1")
        partial = paths.BUILDS / "llama" / "b2"
        partial.mkdir()
        damaged = self.make("b3", "3")
        (damaged / builds.INFO).write_text("{")
        builds.new_build("llama", "b4")
        self.assertFalse(partial.exists())
        self.assertTrue(done.exists())
        self.assertTrue(damaged.exists())

    def test_switch_keeps_the_replaced_build_as_previous(self):
        self.assertIsNone(builds.current("llama"))
        old, new = self.make("b1", "1"), self.make("b2", "2")
        builds.switch("llama", old)
        self.assertIsNone(builds.previous("llama"))
        builds.switch("llama", new)
        self.assertEqual((builds.current("llama"), builds.previous("llama")), (new, old))
        self.assertEqual((paths.BUILDS / "llama/current").readlink(), Path("b2"))
        builds.switch("llama", old)
        self.assertEqual((builds.current("llama"), builds.previous("llama")), (old, new))

    def test_prune_keeps_current_previous_and_the_new_build_then_the_newest(self):
        b1, b2, b3, b4, b5 = (self.make(f"b{i}", str(i)) for i in range(1, 6))
        builds.switch("llama", b1)
        builds.switch("llama", b3)
        self.assertEqual(builds.prune("llama", 3), [b4, b2])
        self.assertEqual(builds.finished("llama"), [b5, b3, b1])

    def test_a_held_back_build_does_not_remove_the_rollback_target(self):
        old, now, held = self.make("b1", "1"), self.make("b2", "2"), self.make("b3", "3")
        builds.switch("llama", old)
        builds.switch("llama", now)
        self.assertEqual(builds.prune("llama", 2, also=held), [])
        self.assertEqual(builds.previous("llama"), old)

    def test_prune_below_the_kept_builds_removes_all_others(self):
        old, now = self.make("b1", "1"), self.make("b2", "2")
        extra = [self.make("b3", "3"), self.make("b4", "4")]
        builds.switch("llama", old)
        builds.switch("llama", now)
        self.assertEqual(sorted(builds.prune("llama", 1)), [b.resolve() for b in extra])

    def test_strata_prune_removes_conversions_no_build_uses(self):
        used, unused = paths.MODELS / "strata/Model/aaa", paths.MODELS / "strata/Model/bbb"
        used.mkdir(parents=True)
        unused.mkdir()
        self.assertEqual(strata.prune({"aaa"}), [unused])
        self.assertTrue(used.exists())


@GFX1032
class LlamaBuildTest(unittest.TestCase):
    def build(self, backend):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cfg = config.parse(f'[llama]\nbackend = "{backend}"\n')
        commands = []

        def run(cmd, **kw):
            commands.append((cmd, kw.get("env")))
            if cmd[:2] == ["cmake", "--build"]:
                (Path(cmd[2]) / "bin").mkdir(parents=True)

        with (
            mock.patch.object(paths, "BUILDS", root / "builds"),
            mock.patch.object(paths, "SRC", root / "src"),
            mock.patch.object(builds, "fetch", return_value=(root / "src/llama.cpp", "c0ffee")),
            mock.patch.object(builds, "hip_toolchain", return_value=(Path("/rocm"), Path("/llvm"))),
            mock.patch.object(builds, "rocm_versions", return_value={"rocm-hip": "7.2"}),
            mock.patch.object(builds, "package_versions", return_value={"mesa-vulkan-drivers": "26.2"}),
            mock.patch.object(builds, "run", run),
        ):
            _, record = builds.build_llama(cfg, "b1")
        return commands[0], record

    def test_rocm_and_vulkan_builds(self):
        (configure, env), record = self.build("rocm")
        self.assertIn("-DGGML_HIP=ON", configure)
        self.assertEqual(env["HIP_PATH"], "/rocm")
        self.assertEqual((record["backend"], record["rocm"]), ("rocm", {"rocm-hip": "7.2"}))
        (configure, env), record = self.build("vulkan")
        self.assertIn("-DGGML_VULKAN=ON", configure)
        self.assertNotIn("-DGGML_HIP=ON", configure)
        self.assertTrue(str(configure[configure.index("-B") + 1]).endswith("llama.cpp-build-vulkan"))
        self.assertIsNone(env)
        self.assertEqual(record["backend"], "vulkan")
        self.assertNotIn("rocm", record)
        self.assertEqual(record["mesa"], "26.2")
        self.assertEqual(builds.rocm_changes(record, {"rocm-hip": "7.3"}), [])
        self.assertEqual(builds.backend({}), "rocm")


if __name__ == "__main__":
    unittest.main()
