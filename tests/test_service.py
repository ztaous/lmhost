import unittest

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

    def test_the_weekly_check_only_notifies(self):
        units = service.units(config.DEFAULTS)
        self.assertIn(f"ExecStart={paths.BIN} engine update --check --notify\n", units[service.CHECK])
        self.assertIn("OnCalendar=weekly\n", units[service.CHECK_TIMER])
        off = service.units(config.parse('[updates]\ncheck = "off"\n'))
        self.assertNotIn(service.CHECK_TIMER, off)
        self.assertNotIn(service.CHECK, off)


if __name__ == "__main__":
    unittest.main()
