import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class Cli(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "todo.json"

    def todo(self, *args, today="2026-12-15"):
        env = os.environ | {"TODO_FILE": str(self.file), "TODO_TODAY": today}
        return subprocess.run([sys.executable, "-m", "todo", *args], capture_output=True, text=True, env=env)


class Hidden(Cli):
    def test_due_dates_and_overdue(self):
        self.todo("add", "pay rent", "--due", "2026-12-01")
        self.todo("add", "buy gifts", "--due", "2026-12-20")
        self.todo("add", "call mom")
        self.todo("add", "file taxes", "--due", "2026-11-30")
        self.todo("done", "4")
        self.assertEqual(
            self.todo("list").stdout.splitlines(),
            ["  1 [ ] pay rent (due 2026-12-01)", "  2 [ ] buy gifts (due 2026-12-20)", "  3 [ ] call mom"],
        )
        self.assertEqual(self.todo("list", "--overdue").stdout.splitlines(), ["  1 [ ] pay rent (due 2026-12-01)"])
        self.assertEqual(self.todo("list", "--overdue", "--all").stdout.splitlines(), ["  1 [ ] pay rent (due 2026-12-01)"])
        self.assertEqual(self.todo("list", "--overdue", today="2026-12-21").stdout.count("\n"), 2)

    def test_bad_date(self):
        r = self.todo("add", "x", "--due", "12/31/2026")
        self.assertEqual(r.returncode, 2)
        self.assertFalse(self.file.exists() and json.loads(self.file.read_text()))
