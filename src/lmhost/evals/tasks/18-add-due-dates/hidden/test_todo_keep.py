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


class Keep(Cli):
    def test_basic_flow(self):
        self.assertEqual(self.todo("add", "a").stdout, "added 1\n")
        self.todo("add", "b")
        self.todo("done", "1")
        self.assertEqual(self.todo("list").stdout, "  2 [ ] b\n")
        self.assertEqual(self.todo("list", "--all").stdout, "  1 [x] a\n  2 [ ] b\n")
        self.assertEqual(self.todo("done", "9").returncode, 1)

    def test_old_files_load(self):
        self.file.write_text('[{"id": 4, "text": "old", "done": false}]')
        self.assertEqual(self.todo("list").stdout, "  4 [ ] old\n")
        self.todo("add", "new")
        self.assertEqual(self.todo("list").stdout, "  4 [ ] old\n  5 [ ] new\n")
