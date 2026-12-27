import io
import json
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lmhost import config, doctor, opencode, paths
from reference import GFX1032, REFERENCE
from test_gguf import META, TENSORS, model_file


class ToolTest(unittest.TestCase):
    def check(self, missing, cfg=None):
        report = doctor.Report()
        with (
            mock.patch.object(doctor.gpu, "device", return_value=None),
            mock.patch.object(doctor.shutil, "which", lambda tool: None if tool in missing else tool),
            mock.patch.object(doctor.subprocess, "run") as run,
            mock.patch.object(doctor.shutil, "disk_usage", return_value=mock.Mock(free=100 << 30)),
            mock.patch("sys.stdout", new_callable=io.StringIO) as out,
        ):
            run.return_value.stdout = ""
            doctor.check_system(report, cfg or config.parse(REFERENCE))
        return report.problems, out.getvalue()

    def test_missing_bubblewrap_is_a_warning(self):
        base, _ = self.check(set())
        problems, text = self.check({"bwrap"})
        self.assertEqual(problems, base)
        self.assertIn("warn  the evals need missing programs\n      fix: sudo dnf install bubblewrap", text)

    def test_a_vulkan_backend_needs_its_shader_compiler(self):
        self.assertNotIn("glslc", self.check({"glslc"})[1])
        _, text = self.check({"glslc"}, config.parse('[llama]\nbackend = "vulkan"\n'))
        self.assertIn("warn  build tools missing\n      fix: sudo dnf install glslc", text)

    def test_the_gpu_target_and_its_override(self):
        with GFX1032:
            text = self.check(set())[1]
        self.assertIn(
            "GPU gfx1032: ROCm builds are made for gfx1030 with HSA_OVERRIDE_GFX_VERSION=10.3.0", text
        )
        with mock.patch.multiple(
            doctor.gpu, gfx_version=lambda: 120001, kernel_targets=lambda tuned: set(), ROCBLAS=Path(".")
        ):
            text = self.check(set())[1]
            self.assertIn("FAIL  GPU gfx1201: Fedora's rocBLAS has no kernels for it", text)
            self.assertIn("fix: set gpu.build_target and gpu.hsa_override", text)
            vulkan = config.parse(
                '[llama]\nbackend = "vulkan"\n[models.m]\nfile = "m.gguf"\nengine = "llama"\n'
            )
            text = self.check(set(), vulkan)[1]
        self.assertIn("ok    GPU target: not needed, llama.cpp is built with Vulkan", text)
        with mock.patch.multiple(doctor.gpu, gfx_version=lambda: None):
            self.assertIn("FAIL  the kernel's topology names no GPU target", self.check(set())[1])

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
        self.cfg = config.parse(REFERENCE)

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


def report(check, *args):
    r = doctor.Report()
    with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
        check(r, *args)
    return r.problems, out.getvalue()


class ServiceCheckTest(unittest.TestCase):
    def setUp(self):
        self.cfg = config.parse(REFERENCE)
        self.state = {}
        for patcher in (
            mock.patch.object(doctor.service, "installed", return_value=True),
            mock.patch.object(doctor.service, "stale_units", return_value=[]),
            mock.patch.object(doctor.service, "state", lambda unit: self.state.get(unit, "inactive")),
            mock.patch.object(doctor.service, "active", lambda unit: self.state.get(unit) == "active"),
            mock.patch.object(doctor, "port_free", return_value=True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_listening_socket(self):
        self.state[doctor.service.SOCKET] = "active"
        problems, text = report(doctor.check_service, self.cfg)
        self.assertEqual(problems, 0)
        self.assertIn("ok    service units match the settings", text)
        self.assertIn("ok    the socket listens on 127.0.0.1:8080", text)

    def test_units_missing_or_stale(self):
        with mock.patch.object(doctor.service, "installed", return_value=False):
            self.assertEqual(report(doctor.check_service, self.cfg)[0], 1)
        with mock.patch.object(doctor.service, "stale_units", return_value=["lmhost.socket"]):
            self.assertIn(
                "do not match the settings: lmhost.socket", report(doctor.check_service, self.cfg)[1]
            )

    def test_socket_not_listening_or_port_taken(self):
        problems, text = report(doctor.check_service, self.cfg)
        self.assertEqual(problems, 1)
        self.assertIn("fix: systemctl --user enable --now lmhost.socket", text)
        with mock.patch.object(doctor, "port_free", return_value=False):
            problems, text = report(doctor.check_service, self.cfg)
        self.assertEqual(problems, 2)
        self.assertIn("another program uses 127.0.0.1:8080", text)
        self.assertIn("another program uses the engine port 127.0.0.1:8081", text)


class PortTest(unittest.TestCase):
    def test_a_listening_port_is_not_free(self):
        with socket.create_server(("127.0.0.1", 0)) as s:
            self.assertFalse(doctor.port_free("127.0.0.1", s.getsockname()[1]))


class BuildCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.build = Path(tmp.name) / "b13712-1"
        self.build.mkdir()
        self.record = {"ref": "b13712", "conversion": "c1", "rocm": {}}
        (self.build / "build-info.json").write_text(json.dumps(self.record))
        for patcher in (
            mock.patch.object(paths, "MODELS", Path(tmp.name) / "models"),
            mock.patch.object(doctor.builds, "rocm_versions", return_value={}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.llama = config.parse('[models.a]\nfile = "a"\nengine = "llama"\n')

    def run_check(self, cfg, engine, ldd="", probe=0):
        def fake(argv, **kw):
            out = ldd if argv[0] == "ldd" else ""
            return subprocess.CompletedProcess(argv, 0 if argv[0] == "ldd" else probe, out, "")

        with (
            mock.patch.object(doctor.builds, "current", return_value=self.build),
            mock.patch.object(doctor.subprocess, "run", fake),
        ):
            return report(doctor.check_build, cfg, engine)

    def test_an_unused_engine_is_skipped(self):
        self.assertEqual(
            report(doctor.check_build, self.llama, "strata"),
            (0, "ok    strata: skipped, no preset uses it\n"),
        )

    def test_a_missing_build_fails_only_for_the_selected_engine(self):
        with mock.patch.object(doctor.builds, "current", return_value=None):
            self.assertEqual(report(doctor.check_build, self.llama, "llama")[0], 1)
            problems, text = report(doctor.check_build, config.parse(REFERENCE), "llama")
        self.assertEqual(problems, 0)
        self.assertIn("warn  llama: no build", text)

    def test_a_build_for_another_gpu_target_needs_a_rebuild(self):
        (self.build / "build-info.json").write_text(json.dumps(self.record | {"gpu_target": "gfx1032"}))
        with GFX1032:
            problems, text = self.run_check(self.llama, "llama")
        self.assertEqual(problems, 1)
        self.assertIn("FAIL  llama: build b13712-1 is made for gfx1032, the GPU target is gfx1030", text)
        self.assertIn("fix: lmhost engine update llama --rebuild", text)

    def test_a_working_build_and_one_with_missing_libraries(self):
        self.assertEqual(self.run_check(self.llama, "llama"), (0, "ok    llama: build b13712-1 starts\n"))
        problems, text = self.run_check(self.llama, "llama", ldd="libhipblas.so => not found")
        self.assertEqual(problems, 1)
        self.assertIn("fix: lmhost engine update llama --rebuild", text)
        self.assertEqual(self.run_check(self.llama, "llama", probe=1)[0], 1)

    def test_a_rocm_change_needs_a_rebuild(self):
        self.record["rocm"] = {"rocm-hip": "7.1"}
        (self.build / "build-info.json").write_text(json.dumps(self.record))
        with mock.patch.object(doctor.builds, "rocm_versions", return_value={"rocm-hip": "7.2"}):
            problems, text = self.run_check(self.llama, "llama")
        self.assertEqual(problems, 1)
        self.assertIn("ROCm changed since this build (rocm-hip 7.1 -> 7.2)", text)

    def test_a_build_of_another_backend_needs_a_rebuild(self):
        vulkan = config.parse('[llama]\nbackend = "vulkan"\n[models.a]\nfile = "a"\nengine = "llama"\n')
        problems, text = self.run_check(vulkan, "llama")
        self.assertEqual(problems, 0)
        self.assertIn("warn  llama: build b13712-1 uses rocm, the settings ask for vulkan", text)

    def test_strata_needs_its_converted_model(self):
        cfg = config.parse(REFERENCE)
        problems, text = self.run_check(cfg, "strata")
        self.assertEqual(problems, 1)
        self.assertIn("strata: the model is not converted for this build", text)
        data = doctor.strata.data_dir(config.selected(cfg), self.record)
        data.mkdir(parents=True)
        (data / doctor.strata.DONE).touch()
        self.assertEqual(self.run_check(cfg, "strata")[0], 0)


class ModelCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "m.gguf"
        self.cfg = config.parse(f'[models.a]\nfile = "{self.file}"\nengine = "llama"\n')

    def test_missing_unusable_short_and_complete_files(self):
        self.assertIn("FAIL  model file not found", report(doctor.check_model, self.cfg)[1])
        self.file.write_bytes(b"not a gguf")
        self.assertIn("FAIL  model file is not usable", report(doctor.check_model, self.cfg)[1])
        self.file.write_bytes(model_file(META, TENSORS, 10))
        self.assertIn("FAIL  model file is shorter than its data", report(doctor.check_model, self.cfg)[1])
        self.file.write_bytes(model_file(META, TENSORS, 400))
        self.assertEqual(report(doctor.check_model, self.cfg), (0, "ok    model file present (0.0 GB)\n"))


class MemoryCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.conf = self.dir / "sysctl.conf"
        self.conf.write_text("vm.swappiness=35\n")
        for patcher in (
            mock.patch.object(doctor.memory, "zram_only", return_value=True),
            mock.patch.object(doctor.memory, "swappiness", return_value=100),
            mock.patch.object(doctor, "SYSCTL_CONF", self.conf),
            mock.patch.object(paths, "LOGS", self.dir / "logs"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def check(self, settings='[models.a]\nfile = "m"\nengine = "strata"\n'):
        report = doctor.Report()
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            doctor.check_memory(report, config.parse(settings))
        self.assertEqual(report.problems, 0)
        return out.getvalue()

    def test_swappiness_with_zram(self):
        self.assertEqual(self.check(), "")
        with mock.patch.object(doctor.memory, "swappiness", return_value=35):
            text = self.check()
            self.assertIn("warn  vm.swappiness is 35; with swap on zram only, use 100", text)
            self.assertIn(
                "fix: printf 'vm.swappiness = 100\\n' | sudo tee /etc/sysctl.d/90-lmhost.conf\n", text
            )
            self.assertIn("sudo sed -i '/^\\s*vm.swappiness/d' /etc/sysctl.conf\n", text)
            self.conf.write_text("")
            self.assertNotIn("sed -i", self.check())
            with mock.patch.object(doctor.memory, "zram_only", return_value=False):
                self.assertNotIn("swappiness", self.check())

    def test_few_strata_expert_slots(self):
        (self.dir / "logs").mkdir()
        log = self.dir / "logs/strata.log"
        log.write_text("strata generate: expert cache 2050 slots, 3.64 GiB of VRAM\n")
        self.assertNotIn("expert slots", self.check())
        log.write_text(log.read_text() + "strata generate: expert cache 1200 slots, 2.10 GiB of VRAM\n")
        self.assertIn("warn  Strata started with 1200 expert slots", self.check())
        fp16 = '[strata]\nkv = "fp16"\n[models.a]\nfile = "m"\nengine = "strata"\n'
        self.assertNotIn("expert slots", self.check(fp16))


class SwapTest(unittest.TestCase):
    def test_zram_and_swappiness_from_system_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            (proc / "sys/vm").mkdir(parents=True)
            (proc / "sys/vm/swappiness").write_text("35\n")
            (proc / "swaps").write_text(
                "Filename Type Size Used Priority\n/dev/zram0 partition 8388604 0 100\n"
            )
            block = proc / "block"
            (block / "zram0").mkdir(parents=True)
            (block / "zram0/backing_dev").write_text("none\n")
            with (
                mock.patch.object(doctor.memory, "PROC", proc),
                mock.patch.object(doctor.memory, "BLOCK", block),
            ):
                self.assertTrue(doctor.memory.zram_only())
                self.assertEqual(doctor.memory.swappiness(), 35)
                (block / "zram0/backing_dev").write_text("/dev/sda3\n")
                self.assertFalse(doctor.memory.zram_only())
                (block / "zram0/backing_dev").write_text("none\n")
                (proc / "swaps").write_text((proc / "swaps").read_text() + "/swapfile file 100 0 -2\n")
                self.assertFalse(doctor.memory.zram_only())


class RunTest(unittest.TestCase):
    def run_doctor(self, settings, stale=None, repo_exists=True):
        checks = (
            "check_service",
            "check_build",
            "check_model",
            "check_opencode",
            "check_memory",
            "check_system",
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(settings)
            repo = Path(tmp) / "repo"
            if repo_exists:
                (repo / "src/lmhost").mkdir(parents=True)
            patches = [mock.patch.object(doctor, name) for name in checks] + [
                mock.patch.object(paths, "CONFIG", path),
                mock.patch.object(doctor, "stale_install", return_value=stale),
                mock.patch.object(doctor, "install_info", return_value={"repo": str(repo)}),
                mock.patch("sys.stdout", new_callable=io.StringIO),
            ]
            for patcher in patches:
                patcher.start()
            try:
                code = doctor.run()
                text = sys.stdout.getvalue()
            finally:
                for patcher in patches:
                    patcher.stop()
        return code, text

    def test_a_clean_setup(self):
        code, text = self.run_doctor("")
        self.assertEqual(code, 0)
        self.assertIn("ok    settings valid", text)
        self.assertIn("ok    installed tool matches its repo checkout", text)
        self.assertTrue(text.endswith("\nno problems found\n"))

    def test_invalid_settings_and_a_stale_install_are_problems(self):
        code, text = self.run_doctor(
            "[llama]\nthred = 1\n", stale="the repo has changes that are not installed"
        )
        self.assertEqual(code, 1)
        self.assertIn("fix: lmhost config edit", text)
        self.assertIn("2 problems found", text)

    def test_a_moved_repo_is_a_warning(self):
        code, text = self.run_doctor("", repo_exists=False)
        self.assertEqual(code, 0)
        self.assertIn("is not found, so the install was not compared with it", text)


if __name__ == "__main__":
    unittest.main()
