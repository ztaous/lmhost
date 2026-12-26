import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lmhost import install, paths


class InstallOrderTest(unittest.TestCase):
    def test_invalid_settings_leave_the_service_alone(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        with (
            mock.patch.multiple(
                paths,
                DATA=root / "data",
                APP=root / "data" / "app",
                BIN=root / "bin" / "lmhost",
                CONFIG=root / "config.toml",
            ),
            mock.patch.object(install.config, "load", side_effect=install.ConfigError("bad", None)),
            mock.patch.object(install.service, "install") as units,
            mock.patch("sys.stdout"),
            mock.patch("sys.stderr"),
        ):
            self.assertEqual(install.main(), 1)
            units.assert_not_called()
            self.assertTrue((root / "bin" / "lmhost").exists())
            install.config.load.side_effect = None
            install.config.load.return_value = {"service": {"listen": "127.0.0.1:8080"}}
            self.assertEqual(install.main(), 0)
            units.assert_called_once()


if __name__ == "__main__":
    unittest.main()
