import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lmhost import config, paths, service


class UnitsTest(unittest.TestCase):
    def test_default_units(self):
        units = service.units(config.DEFAULTS)
        self.assertIn("ListenStream=127.0.0.1:8080\nService=lmhost-proxy.service\n", units[service.SOCKET])
        self.assertIn("--exit-idle-time=15min 127.0.0.1:8081\n", units[service.PROXY])
        self.assertIn("BindsTo=lmhost-engine.service\n", units[service.PROXY])
        self.assertIn(f"ExecStart={paths.BIN} serve\n", units[service.ENGINE])
        self.assertIn("http://127.0.0.1:8081/health > /dev/null; do kill -0 $$MAINPID", units[service.ENGINE])
        self.assertIn("StopWhenUnneeded=yes\n", units[service.ENGINE])

    def test_settings_reach_the_units(self):
        cfg = config.parse('[service]\nlisten = "127.0.0.1:9000"\nidle_stop = "1h"\n')
        units = service.units(cfg)
        self.assertIn("ListenStream=127.0.0.1:9000\n", units[service.SOCKET])
        self.assertIn("--exit-idle-time=1h 127.0.0.1:9001\n", units[service.PROXY])
        self.assertIn("http://127.0.0.1:9001/health", units[service.ENGINE])

    def test_the_proxy_and_engine_run_in_the_slice(self):
        units = service.units(config.DEFAULTS)
        self.assertIn("[Service]\nSlice=lmhost.slice\n", units[service.PROXY])
        engine = units[service.ENGINE]
        self.assertIn("[Service]\nSlice=lmhost.slice\n", engine)
        self.assertNotIn("Weight", engine)

    def test_the_weekly_check_only_notifies(self):
        units = service.units(config.DEFAULTS)
        self.assertIn(f"ExecStart={paths.BIN} engine update --check --notify\n", units[service.CHECK])
        self.assertIn("OnCalendar=weekly\n", units[service.CHECK_TIMER])
        off = service.units(config.parse('[updates]\ncheck = "off"\n'))
        self.assertNotIn(service.CHECK_TIMER, off)
        self.assertNotIn(service.CHECK, off)


class Systemd:
    """Records systemctl calls; `is-active` answers from `active`."""

    def __init__(self, active=()):
        self.calls, self.active = [], set(active)

    def __call__(self, *args, check=True):
        self.calls.append(args)
        out = "active" if args[0] == "is-active" and args[1] in self.active else "inactive"
        return subprocess.CompletedProcess(args, 0, out + "\n", "")


class UnitFilesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.units = Path(tmp.name) / "units"
        self.systemd = Systemd()
        for patcher in (
            mock.patch.object(paths, "UNITS", self.units),
            mock.patch.object(service, "systemctl", self.systemd),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_install_writes_enables_and_starts(self):
        service.install(config.DEFAULTS)
        self.assertTrue(service.installed())
        self.assertEqual(service.stale_units(config.DEFAULTS), [])
        self.assertEqual(sorted(p.name for p in self.units.iterdir()), sorted(service.ALL_UNITS))
        self.assertIn(("daemon-reload",), self.systemd.calls)
        self.assertIn(("enable", "--quiet", service.SOCKET), self.systemd.calls)
        self.assertIn(("enable", "--now", "--quiet", service.CHECK_TIMER), self.systemd.calls)
        self.assertEqual(self.systemd.calls[-1], ("start", service.SOCKET))

    def test_unchanged_units_are_not_rewritten(self):
        service.install(config.DEFAULTS)
        self.systemd.calls.clear()
        self.assertFalse(service.write_units(config.DEFAULTS))
        self.assertNotIn(("daemon-reload",), self.systemd.calls)

    def test_turning_the_check_off_removes_its_units(self):
        service.install(config.DEFAULTS)
        off = config.parse('[updates]\ncheck = "off"\n')
        self.assertEqual(service.stale_units(off), [service.CHECK, service.CHECK_TIMER])
        self.assertTrue(service.write_units(off))
        self.assertFalse((self.units / service.CHECK_TIMER).exists())
        self.assertIn(("disable", "--now", "--quiet", service.CHECK_TIMER), self.systemd.calls)

    def test_a_new_address_restarts_a_listening_socket(self):
        service.install(config.DEFAULTS)
        self.assertEqual(service.listen_of_installed(), "127.0.0.1:8080")
        self.systemd.active.add(service.SOCKET)
        moved = config.parse('[service]\nlisten = "127.0.0.1:9000"\n')
        service.install(moved)
        self.assertEqual(self.systemd.calls[-1], ("restart", service.SOCKET))
        self.assertEqual(service.listen_of_installed(), "127.0.0.1:9000")

    def test_uninstall_removes_every_unit(self):
        service.install(config.DEFAULTS)
        service.uninstall()
        self.assertEqual(list(self.units.iterdir()), [])
        self.assertIsNone(service.listen_of_installed())
        self.assertIn(("disable", "--now", "--quiet", service.SOCKET), self.systemd.calls)

    def test_state_and_stop(self):
        self.systemd.active.add(service.PROXY)
        self.assertTrue(service.active(service.PROXY))
        self.assertEqual(service.state(service.ENGINE), "inactive")
        service.stop()
        self.assertEqual(self.systemd.calls[-1], ("stop", service.PROXY, service.ENGINE))


class SystemctlTest(unittest.TestCase):
    def test_a_failure_raises_with_stderr(self):
        failed = subprocess.CompletedProcess([], 1, "", "Unit x not found.\n")
        with mock.patch.object(service.subprocess, "run", return_value=failed):
            with self.assertRaisesRegex(
                service.LlmError, "systemctl --user start x failed:\nUnit x not found"
            ):
                service.systemctl("start", "x")
            self.assertEqual(service.systemctl("start", "x", check=False).returncode, 1)

    def test_start_fails_when_the_socket_does_not_answer(self):
        cfg = config.parse('[service]\nlisten = "127.0.0.1:1"\n')
        with self.assertRaisesRegex(service.LlmError, "the engine did not start"):
            service.start(cfg)


if __name__ == "__main__":
    unittest.main()
