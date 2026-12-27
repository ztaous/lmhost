import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from lmhost import config, results
from lmhost.evals import __main__ as evals_main
from lmhost.evals import runner


def result_file(folder, name, passed):
    """A v2 eval result file; passed maps each task to its trial outcomes."""
    path = Path(folder) / f"{name}.jsonl"
    results.start(path, {"type": "manifest", "schema": results.SCHEMA})
    for task, trials in passed.items():
        for n, ok in enumerate(trials, 1):
            row = {
                "task": task,
                "run": n,
                "passed": ok,
                "seconds": 10.0 * n,
                "turns": 3,
                "output_tokens": 100,
            }
            row |= {"reasoning_tokens": 0, "tool_errors": 0, "peak_context": 5000}
            results.append(path, row)
    return path


class TaskSetTest(unittest.TestCase):
    def test_every_task_is_complete(self):
        for task in runner.task_dirs():
            info = runner.task_info(task)
            self.assertIn(info["tier"], (1, 2, 3), task.name)
            for name in ("prompt.md", "check.py"):
                self.assertTrue((task / name).is_file(), f"{task.name}/{name}")
            self.assertTrue((task / "solution").is_dir(), task.name)
            for name in info.get("fail_to_pass", []) + info.get("keep_passing", []):
                self.assertTrue((task / "hidden" / name).is_file(), f"{task.name}/hidden/{name}")

    def test_tiers_select_tasks(self):
        tier1 = runner.task_dirs(tiers=[1])
        self.assertTrue(tier1)
        self.assertTrue(all(runner.task_info(t)["tier"] == 1 for t in tier1))
        self.assertEqual(len(runner.task_dirs(tiers=[1, 2, 3])), len(runner.task_dirs()))
        self.assertEqual([t.name for t in runner.task_dirs(["04"])], ["04-fix-off-by-one"])

    def test_hashes_follow_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = Path(tmp) / "01-x"
            (task / "start").mkdir(parents=True)
            (task / "start" / "a.py").write_text("a = 1\n")
            before = runner.tree_hash(task)
            (task / "start" / "__pycache__").mkdir()
            (task / "start" / "__pycache__" / "a.pyc").write_bytes(b"\0")
            self.assertEqual(runner.tree_hash(task), before)
            (task / "start" / "a.py").write_text("a = 2\n")
            self.assertNotEqual(runner.tree_hash(task), before)
        self.assertEqual(len(runner.harness_hash()), 12)


class ResultsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def test_summary_reports_share_interval_and_failures(self):
        path = result_file(
            self.dir, "a", {"01-x": [True, True], "02-y": [True, False], "03-z": [False, False]}
        )
        out = io.StringIO()
        with redirect_stdout(out):
            runner.summary([path])
        text = out.getvalue()
        self.assertIn("passed 50 % of 6 trials", text)
        self.assertIn("1 of 3 tasks passed every trial", text)
        self.assertIn("failed: 02 (1 of 2), 03 (2 of 2)", text)

    def test_summary_reads_v1_files(self):
        path = Path(self.dir) / "old.jsonl"
        row = {"task": "01-x", "passed": True, "seconds": 5, "turns": 2, "output_tokens": 9}
        row |= {"reasoning_tokens": 0, "tool_errors": 0, "peak_context": 100}
        path.write_text(json.dumps(row) + "\n")
        with redirect_stdout(io.StringIO()) as out:
            runner.summary([path])
        self.assertIn("passed 100 % of 1 trials", out.getvalue())

    def test_per_task_table(self):
        a = result_file(self.dir, "a", {"01-x": [True, False]})
        b = result_file(self.dir, "b", {"01-x": [True, True], "02-y": [False, False]})
        with redirect_stdout(io.StringIO()) as out:
            runner.per_task([a, b])
        self.assertEqual(
            out.getvalue().splitlines(),
            ["| Task | a | b |", "|---|---|---|", "| 01-x | 1/2 | 2/2 |", "| 02-y | - | 0/2 |"],
        )

    def test_compare_is_paired_over_common_tasks(self):
        tasks = {f"{n:02d}-t": [False, False] for n in range(10)}
        a = result_file(self.dir, "a", tasks)
        b = result_file(self.dir, "b", {name: [True, True] for name in tasks})
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(runner.compare(a, b), 0)
        self.assertIn("+100 points", out.getvalue())
        self.assertIn("b passes more", out.getvalue())
        same = result_file(self.dir, "c", tasks)
        with redirect_stdout(io.StringIO()) as out:
            runner.compare(a, same)
        self.assertIn("no clear difference", out.getvalue())
        other = result_file(self.dir, "d", {"99-q": [True]})
        with redirect_stdout(io.StringIO()):
            self.assertEqual(runner.compare(a, other), 1)


@unittest.skipUnless(
    shutil.which("bwrap") and not sys.executable.startswith(tuple(f"{f}/" for f in runner.HIDDEN)),
    "needs bubblewrap and a Python outside the folders the sandbox hides",
)
class VerifyTest(unittest.TestCase):
    def test_keep_passing_tests_must_pass_on_the_start_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = Path(tmp) / "01-demo"
            for sub in ("start", "solution", "hidden"):
                (task / sub).mkdir(parents=True)
            (task / "start" / "m.py").write_text("def f():\n    return 1\n")
            (task / "solution" / "m.py").write_text("def f():\n    return 2\n")
            (task / "hidden" / "test_new.py").write_text(
                "import unittest\nfrom m import f\n\n\nclass T(unittest.TestCase):\n"
                "    def test_f(self):\n        self.assertEqual(f(), 2)\n"
            )
            (task / "hidden" / "test_old.py").write_text(
                "import unittest\nimport m\n\n\nclass T(unittest.TestCase):\n"
                "    def test_f(self):\n        self.assertTrue(callable(m.f))\n"
            )
            (task / "task.toml").write_text(
                'tier = 2\nfail_to_pass = ["test_new.py"]\nkeep_passing = ["test_old.py"]\n'
            )
            (task / "check.py").write_text("from checklib import hidden_tests\n\nhidden_tests()\n")
            with mock.patch.object(runner, "TASKS", Path(tmp)), redirect_stdout(io.StringIO()) as out:
                self.assertEqual(runner.verify(), 0)
            self.assertIn("ok   01-demo", out.getvalue())
            self.assertIn("fail-to-pass tests fail: test_f", out.getvalue())
            (task / "hidden" / "test_old.py").write_text(
                "import unittest\n\n\nclass T(unittest.TestCase):\n"
                "    def test_g(self):\n        self.fail()\n"
            )
            with mock.patch.object(runner, "TASKS", Path(tmp)), redirect_stdout(io.StringIO()) as out:
                self.assertEqual(runner.verify(), 1)
            self.assertIn("start -> keep-passing tests fail: test_g", out.getvalue())


class SuiteTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.cfg = config.parse("")
        manifest = mock.patch.object(
            runner.results,
            "manifest",
            side_effect=lambda *a, **kw: {"type": "manifest", "opencode": "2.6.7"} | kw,
        )
        for patcher in (
            mock.patch.object(runner, "RESULTS", self.dir / "results"),
            mock.patch.object(runner, "LOGS", self.dir / "logs"),
            manifest,
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def outcome(self, task, *args):
        passed = task.name.startswith("01")
        return {
            "passed": passed,
            "check": "" if passed else "wrong",
            "seconds": 1.0,
            "turns": 2,
            "tool_calls": 1,
            "tool_errors": 0,
            "output_tokens": 10,
            "timed_out": False,
        }

    def test_rows_and_manifest_record_tiers_and_task_hashes(self):
        with (
            mock.patch.object(runner.urllib.request, "urlopen"),
            mock.patch.object(runner, "run_task", side_effect=self.outcome),
            redirect_stdout(io.StringIO()),
        ):
            out = runner.run_suite(self.cfg, "x", "m", "e", repeat=2, tasks=["01", "11"])
        head, rows = results.read(out)
        names = [d.name for d in runner.task_dirs(["01", "11"])]
        self.assertEqual(sorted(head["tasks"]), names)
        self.assertEqual((len(head["harness"]), len(head["task_set"]), head["repeat"]), (12, 12, 2))
        self.assertEqual(
            [(r["task"], r["run"], r["tier"]) for r in rows],
            [(names[0], 1, 1), (names[1], 1, 2), (names[0], 2, 1), (names[1], 2, 2)],
        )
        self.assertEqual([r["task_hash"] for r in rows], [head["tasks"][r["task"]] for r in rows])
        self.assertEqual([r["passed"] for r in rows], [True, False, True, False])

    def test_an_unreachable_service_leaves_no_result_file(self):
        with mock.patch.object(runner.urllib.request, "urlopen", side_effect=OSError("refused")):
            with self.assertRaises(OSError):
                runner.run_suite(self.cfg, "x", "m", "e", tasks=["01"])
        self.assertEqual(list((self.dir / "results").glob("*.jsonl")), [])

    def test_quick_runs_tiers_1_and_2_once(self):
        cfg = config.parse('[models.a]\nfile = "m.gguf"\nengine = "strata"\n')
        with (
            mock.patch.object(evals_main.config, "load", return_value=cfg),
            mock.patch.object(evals_main.builds, "require_current", return_value=Path("b1")),
            mock.patch.object(evals_main.runner, "run_suite", return_value=self.dir / "out.jsonl") as suite,
            mock.patch.object(evals_main.runner, "summary"),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(evals_main.main(["--quick"]), 0)
        args, kwargs = suite.call_args
        self.assertEqual((args[4], kwargs["tiers"]), (1, [1, 2]))
