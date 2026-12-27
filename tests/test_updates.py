import io
import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest import mock

from lmhost import builds, config, paths, releases, selftest, strata, updates
from reference import GFX1032, REFERENCE


def result(gen=30.0, pp=700.0, passed=True):
    return {"passed": passed, "chat": passed, "tool_call": passed, "gen_tps": gen, "pp_tps": pp}


def passed():
    return result()


class DecideTest(unittest.TestCase):
    def test_a_build_at_90_percent_speed_takes_over(self):
        self.assertTrue(updates.decide(result(27.0, 630.0), result())[0])

    def test_a_slower_build_is_held_back(self):
        ok, reason = updates.decide(result(26.9), result())
        self.assertFalse(ok)
        self.assertIn("generation speed", reason)
        self.assertFalse(updates.decide(result(pp=600.0), result())[0])

    def test_a_failed_tool_call_is_held_back(self):
        new = result() | {"tool_call": False, "passed": False}
        self.assertFalse(updates.decide(new, result())[0])

    def test_without_a_working_current_build_passing_is_enough(self):
        self.assertTrue(updates.decide(result(1.0, 1.0), None)[0])
        self.assertTrue(updates.decide(result(1.0, 1.0), result(passed=False))[0])


@GFX1032
class UpdateTest(unittest.TestCase):
    """updates.update with the build, the conversion and the self-test replaced by fakes."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.builds, self.cfg, self.results = builds, config.parse(REFERENCE), {}
        root = Path(tmp.name)

        def build(cfg, ref):
            folder = builds.new_build("llama", ref)
            (folder / builds.INFO).write_text(
                json.dumps(
                    {
                        "ref": ref,
                        "built": folder.name,
                        "gpu_target": "gfx1030",
                        "backend": cfg["llama"]["backend"],
                    }
                )
            )
            return folder, builds.info(folder)

        def run(cfg, engine, folder, pause=True):
            record = builds.info(folder)
            record["selftest"] = self.results.get(record["ref"], passed())
            builds.write_info(folder, record)
            return record["selftest"]

        for patcher in (
            mock.patch.object(paths, "BUILDS", root),
            mock.patch.dict(builds.BUILDERS, {"llama": build}),
            mock.patch.object(releases, "latest", lambda engine: "b3"),
            mock.patch.object(selftest, "api_paused", nullcontext),
            mock.patch.object(selftest, "run", run),
            mock.patch.object(
                selftest,
                "run_builds",
                lambda cfg, engine, tested, pause=True: [
                    run(cfg, engine, folder, pause) for folder in tested
                ],
            ),
            mock.patch.object(builds, "rocm_versions", dict),
            mock.patch("sys.stdout", new_callable=io.StringIO),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.build = build

    def test_without_a_current_build_a_failing_build_is_held_back(self):
        self.results["b3"] = passed() | {"passed": False, "tool_call": False}
        self.assertFalse(updates.update(self.cfg, "llama"))
        self.assertIsNone(self.builds.current("llama"))

    def test_a_passing_build_takes_over_and_the_old_one_is_previous(self):
        old, _ = self.build(self.cfg, "b2")
        self.builds.switch("llama", old)
        self.assertTrue(updates.update(self.cfg, "llama"))
        self.assertEqual(self.builds.info(self.builds.current("llama"))["ref"], "b3")
        self.assertEqual(self.builds.previous("llama"), old)

    def test_an_untested_build_of_the_release_is_tested_not_built_again(self):
        old, _ = self.build(self.cfg, "b2")
        self.builds.switch("llama", old)
        leftover, _ = self.build(self.cfg, "b3")
        self.assertTrue(updates.update(self.cfg, "llama"))
        self.assertEqual(self.builds.current("llama"), leftover.resolve())

    def test_a_held_back_build_is_tested_again(self):
        old, _ = self.build(self.cfg, "b2")
        self.builds.switch("llama", old)
        self.results["b3"] = result(passed=False)
        self.assertFalse(updates.update(self.cfg, "llama"))
        del self.results["b3"]
        self.assertTrue(updates.update(self.cfg, "llama"))
        self.assertEqual(self.builds.info(self.builds.current("llama"))["ref"], "b3")

    def test_update_after_a_rollback_does_not_switch_back(self):
        old, _ = self.build(self.cfg, "b2")
        self.builds.switch("llama", old)
        self.assertTrue(updates.update(self.cfg, "llama"))
        self.builds.switch("llama", self.builds.previous("llama"))
        self.assertTrue(updates.update(self.cfg, "llama"))
        self.assertEqual(self.builds.current("llama"), old.resolve())

    def test_update_to_an_older_previous_build_tests_it(self):
        old, _ = self.build(self.cfg, "b2")
        self.builds.switch("llama", old)
        self.assertTrue(updates.update(self.cfg, "llama"))
        self.assertTrue(updates.install(self.cfg, "llama", "b2"))
        self.assertEqual(self.builds.current("llama"), old.resolve())

    def test_after_a_rollback_to_tests_the_newer_build_again(self):
        old, _ = self.build(self.cfg, "b2")
        self.builds.switch("llama", old)
        updates.update(self.cfg, "llama")
        self.builds.switch("llama", self.builds.previous("llama"))
        self.assertTrue(updates.install(self.cfg, "llama", "b3"))
        self.assertEqual(self.builds.info(self.builds.current("llama"))["ref"], "b3")

    def test_install_tests_and_keeps_the_current_version_without_building(self):
        old, _ = self.build(self.cfg, "b2")
        self.builds.switch("llama", old)
        with mock.patch.dict(builds.BUILDERS, {"llama": mock.Mock()}) as builders:
            self.assertTrue(updates.install(self.cfg, "llama", "b2"))
            builders["llama"].assert_not_called()
        self.assertEqual(self.builds.current("llama"), old.resolve())
        self.assertTrue(self.builds.info(old)["selftest"]["passed"])

    def test_install_uses_a_build_only_if_it_passes(self):
        self.results["b1"] = result(passed=False)
        self.assertFalse(updates.install(self.cfg, "llama", "b1"))
        self.assertIsNone(self.builds.current("llama"))
        self.results["b4"] = result(gen=1.0, pp=1.0)
        self.assertTrue(updates.install(self.cfg, "llama", "b4"))
        self.assertEqual(self.builds.info(self.builds.current("llama"))["ref"], "b4")

    def test_a_build_for_another_gpu_target_is_built_again(self):
        made, _ = self.build(self.cfg, "b3")
        other = made.rename(made.with_name("b3-other"))
        self.builds.write_info(other, self.builds.info(other) | {"gpu_target": "gfx1100"})
        self.assertTrue(updates.install(self.cfg, "llama", "b3"))
        self.assertNotEqual(self.builds.current("llama"), other.resolve())

    def test_rebuild_builds_the_current_version_again(self):
        made, _ = self.build(self.cfg, "b2")
        old = made.rename(made.with_name("b2-old"))
        self.builds.switch("llama", old)
        self.assertTrue(updates.update(self.cfg, "llama", rebuild=True))
        now = self.builds.current("llama")
        self.assertNotEqual(now, old.resolve())
        self.assertEqual(self.builds.info(now)["ref"], "b2")

    def test_a_backend_change_builds_again_without_a_speed_comparison(self):
        made, _ = self.build(self.cfg, "b2")
        old = made.rename(made.with_name("b2-rocm"))
        self.builds.switch("llama", old)
        vulkan = config.parse('[llama]\nbackend = "vulkan"\n' + REFERENCE)
        with mock.patch.object(selftest, "run_builds", side_effect=AssertionError("compared")):
            self.assertTrue(updates.install(vulkan, "llama", "b2"))
            installed = self.builds.current("llama")
            self.assertNotEqual(installed, old.resolve())
            self.builds.switch("llama", old)
            installed.rename(installed.with_name("b2-vulkan"))
            self.assertTrue(updates.update(vulkan, "llama", rebuild=True))
            self.builds.switch("llama", old)
            self.assertTrue(updates.update(vulkan, "llama"))
        now = self.builds.info(self.builds.current("llama"))
        self.assertEqual((now["ref"], builds.backend(now)), ("b3", "vulkan"))

    def test_a_build_made_before_a_rocm_update_is_built_again(self):
        old, _ = self.build(self.cfg, "b2")
        self.builds.switch("llama", old)
        made, _ = self.build(self.cfg, "b3")
        stale = made.rename(made.with_name("b3-old"))
        self.builds.write_info(stale, self.builds.info(stale) | {"rocm": {"rocblas": "1"}})
        with mock.patch.object(builds, "rocm_versions", lambda: {"rocblas": "2"}):
            self.assertTrue(updates.update(self.cfg, "llama"))
        self.assertNotEqual(self.builds.current("llama"), stale.resolve())
        self.assertEqual(self.builds.info(self.builds.current("llama"))["ref"], "b3")


class CheckTest(unittest.TestCase):
    def test_never_built_engines_and_lookup_errors_stay_out_of_the_notice(self):
        def latest(engine):
            if engine == "strata":
                raise builds.LlmError("cannot list strata releases")
            return "b3"

        with (
            mock.patch.object(paths, "BUILDS", Path(tempfile.gettempdir()) / "no-builds"),
            mock.patch.object(builds, "current", lambda engine: None),
            mock.patch.object(releases, "latest", latest),
            mock.patch("sys.stdout"),
        ):
            self.assertEqual(updates.check(config.parse(REFERENCE), ["llama", "strata"]), [])

    def test_the_release_you_rolled_back_from_stays_out_of_the_notice(self):
        with (
            mock.patch.object(updates, "current_ref", lambda engine: "b2"),
            mock.patch.object(updates, "rolled_back_from", lambda engine: Path("b3-1")),
            mock.patch.object(builds, "info", lambda build: {"ref": "b3"}),
            mock.patch.object(releases, "latest", lambda engine: "b3"),
            mock.patch("sys.stdout"),
        ):
            self.assertEqual(updates.check(config.parse(REFERENCE), ["llama"]), [])


@GFX1032
class NotForStrataTest(unittest.TestCase):
    def test_strata_commands_skip_when_no_preset_uses_strata(self):
        cfg = config.parse('[models.small]\nfile = "~/m/small.gguf"\nengine = "llama"\n')
        with mock.patch("sys.stdout"):
            self.assertTrue(updates.update(cfg, "strata"))
            self.assertIsNone(strata.prepare(cfg, Path("/b")))


if __name__ == "__main__":
    unittest.main()
